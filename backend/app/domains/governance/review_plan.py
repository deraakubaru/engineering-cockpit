"""
Drift review plan and server-side construction of acceptance / acknowledgment records.

The baseline gating rules (_evaluate_candidate_gating_rules in baseline_service.py)
require, before a candidate can be promoted:
  * a drift acceptance record covering every HIGH + CONFIRMED finding, and
  * one evidence acknowledgment per (domain, classification_code) scope that has
    UNVERIFIED / NEEDS_REVIEW findings, carrying that scope's exact unique count and
    canonical URN-set digest.

Building those records by hand is error-prone (the live report contains duplicate
URNs, digests must be canonical, counts must be exact), so the UI only collects the
operator's decisions per scope and this module builds the records from the same live
report the candidate freezes. Each decision is pinned to the scope's count and digest
the operator reviewed; if the live scope changed since review, the request is
rejected instead of silently accepting findings nobody looked at.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from app.domains.governance.baseline_schemas import (
    DriftAcceptanceRecordSchema,
    EvidenceAcknowledgmentSchema,
)
from app.domains.governance.canonical_hasher import compute_urn_set_digest

# Limitation categories the gating rules actually accept per domain. HTTP is narrower
# than the schema allows: gating requires an AST category there.
GATING_LIMITATION_CATEGORIES: dict[str, list[str]] = {
    "HTTP": ["AST_GRAMMAR_COVERAGE", "PARTIAL_DYNAMIC_AST"],
    "COMPOSITE": ["DYNAMIC_OR_AMBIGUOUS_SQL_AST"],
    "DATABASE": ["SCHEMA_INTROSPECTION_LIMITATION", "STORED_PROCEDURE_COVERAGE", "VIEW_METADATA_UNAVAILABLE"],
    "ENVIRONMENT": ["EPHEMERAL_ENVIRONMENT", "INACCESSIBLE_SECRET_STORE", "UNRESOLVED_DYNAMIC_ENV_VARS"],
}

UNVERIFIED_CONFIDENCES = ("UNVERIFIED", "NEEDS_REVIEW")
SAMPLE_SIZE = 5


class ReviewDecisionError(ValueError):
    """A decision does not match the live drift report (stale review or bad input)."""


def _urn(f: dict[str, Any]) -> str | None:
    return f.get("finding_urn") or f.get("urn")


def _scope_key(domain: str, classification_code: str) -> str:
    return f"{domain}:{classification_code}"


def _acceptance_groups(findings: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """HIGH+CONFIRMED findings grouped by (domain, classification_code), unique by URN.

    Uses the live instance gating compares against (last occurrence per URN, like the
    gating dict comprehension), so accepted severity/confidence never mismatch.
    """
    last_by_urn = {u: f for f in findings if (u := _urn(f))}
    needed = {u for f in findings if (u := _urn(f)) and f.get("severity") == "HIGH" and f.get("confidence") == "CONFIRMED"}
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for urn in sorted(needed):
        f = last_by_urn[urn]
        groups[(f.get("domain", ""), f.get("classification_code", ""))].append(f)
    return groups


def _acknowledgment_groups(findings: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """UNVERIFIED/NEEDS_REVIEW findings grouped like gating does (first occurrence per URN)."""
    first_by_urn: dict[str, dict[str, Any]] = {}
    for f in findings:
        u = _urn(f)
        if u and f.get("confidence") in UNVERIFIED_CONFIDENCES and u not in first_by_urn:
            first_by_urn[u] = f
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for f in first_by_urn.values():
        groups[(f.get("domain", ""), f.get("classification_code", ""))].append(f)
    return groups


def _covered(findings: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [
        {"finding_urn": _urn(f), "severity": f.get("severity", ""), "confidence": f.get("confidence", "")}
        for f in findings
    ]


def _samples(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"title": f.get("title"), "resource": f.get("resource_canonical_name"), "severity": f.get("severity")}
        for f in findings[:SAMPLE_SIZE]
    ]


_QUOTED = re.compile(r"'([^']+)'")


def _tables(findings: list[dict[str, Any]]) -> list[str]:
    """Database tables ("schema.table") named in the findings, from every finding, not just samples."""
    found: set[str] = set()
    for f in findings:
        for name in _QUOTED.findall(f.get("title") or ""):
            parts = name.split(".")
            if len(parts) >= 2:
                found.add(".".join(parts[:2]))
    return sorted(found)


def _resources(findings: list[dict[str, Any]]) -> list[str]:
    return sorted({f.get("resource_canonical_name") for f in findings if f.get("resource_canonical_name")})


def build_review_plan(report: dict[str, Any]) -> dict[str, Any]:
    """Summarize what an operator must decide before a candidate can pass gating."""
    findings = report.get("findings", [])
    extractors = report.get("extractor_execution", {})
    gov = report.get("governance_status", {})

    hard_blockers: list[str] = []
    critical = {u for f in findings if (u := _urn(f)) and f.get("severity") == "CRITICAL" and f.get("confidence") == "CONFIRMED"}
    if critical:
        hard_blockers.append(f"{len(critical)} confirmed CRITICAL finding(s) must be fixed; they cannot be accepted.")
    for dom, ex in extractors.items():
        st = ex.get("execution_status")
        if st in ("DEGRADED", "FAILED"):
            hard_blockers.append(f"Extractor '{dom}' is {st}; re-run the audit once it is healthy.")
        elif gov.get("audit_completeness") == "PARTIAL":
            if st not in ("SUCCESS", "PARTIAL_SUCCESS"):
                hard_blockers.append(f"Extractor '{dom}' status '{st}' is incompatible with PARTIAL coverage.")
            elif st == "PARTIAL_SUCCESS" and ex.get("completeness") not in ("PARTIAL", "PARTIAL_DYNAMIC"):
                hard_blockers.append(f"Extractor '{dom}' partiality '{ex.get('completeness')}' cannot be acknowledged.")

    acceptance_scopes = []
    for (dom, cls), items in sorted(_acceptance_groups(findings).items()):
        acceptance_scopes.append({
            "scope_key": _scope_key(dom, cls),
            "domain": dom,
            "classification_code": cls,
            "findings_count": len(items),
            "urn_set_digest": compute_urn_set_digest(_covered(items)),
            "resources": _resources(items),
            "tables": _tables(items),
            "samples": _samples(items),
        })

    acknowledgment_scopes = []
    for (dom, cls), items in sorted(_acknowledgment_groups(findings).items()):
        acknowledgment_scopes.append({
            "scope_key": _scope_key(dom, cls),
            "domain": dom,
            "classification_code": cls,
            "findings_count": len(items),
            "urn_set_digest": compute_urn_set_digest(_covered(items)),
            "allowed_limitation_categories": GATING_LIMITATION_CATEGORIES.get(dom, []),
            "resources": _resources(items),
            "tables": _tables(items),
            "samples": _samples(items),
        })

    return {
        "workspace_id": report.get("workspace_id"),
        "evidence_digest": report.get("unified_evidence_digest"),
        "governance_status": gov,
        "hard_blockers": hard_blockers,
        "acceptance_scopes": acceptance_scopes,
        "acknowledgment_scopes": acknowledgment_scopes,
        "audit_timestamp": report.get("audit_timestamp"),
    }


def _parse_future_utc(raw: str, field: str, now: datetime) -> str:
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ReviewDecisionError(f"{field} is not a valid ISO 8601 timestamp: {raw!r}") from exc
    if dt.tzinfo is None:
        raise ReviewDecisionError(f"{field} must include a timezone (e.g. 'Z'): {raw!r}")
    dt = dt.astimezone(UTC)
    if dt <= now:
        raise ReviewDecisionError(f"{field} must be in the future: {raw!r}")
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _check_pinned(scope: str, decision: dict[str, Any], items: list[dict[str, Any]]) -> None:
    live_count = len(items)
    live_digest = compute_urn_set_digest(_covered(items))
    if decision.get("findings_count") != live_count or decision.get("urn_set_digest") != live_digest:
        raise ReviewDecisionError(
            f"Scope {scope} changed since it was reviewed "
            f"(reviewed {decision.get('findings_count')} findings, live {live_count}); reload the review plan."
        )


def build_review_records(
    report: dict[str, Any],
    acceptances: list[dict[str, Any]],
    acknowledgments: list[dict[str, Any]],
    actor: str,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Turn operator decisions into schema-valid records bound to this live report."""
    try:
        return _build_review_records(report, acceptances, acknowledgments, actor, now)
    except ValidationError as exc:
        raise ReviewDecisionError(f"Decision produced an invalid record: {exc.errors()[0].get('msg')}") from exc


def _build_review_records(
    report: dict[str, Any],
    acceptances: list[dict[str, Any]],
    acknowledgments: list[dict[str, Any]],
    actor: str,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Turn operator decisions into schema-valid records bound to this live report."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = report.get("unified_evidence_digest", "")
    findings = report.get("findings", [])
    acc_groups = {_scope_key(d, c): items for (d, c), items in _acceptance_groups(findings).items()}
    ack_groups = {_scope_key(d, c): items for (d, c), items in _acknowledgment_groups(findings).items()}

    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for dec in acceptances:
        key = f"{dec.get('domain')}:{dec.get('classification_code')}"
        if key in seen:
            raise ReviewDecisionError(f"Duplicate acceptance decision for scope {key}.")
        seen.add(key)
        items = acc_groups.get(key)
        if not items:
            raise ReviewDecisionError(f"Scope {key} has no live HIGH confirmed findings to accept; reload the review plan.")
        _check_pinned(key, dec, items)
        rationale = (dec.get("rationale") or "").strip()
        if not rationale:
            raise ReviewDecisionError(f"Acceptance for scope {key} needs a rationale.")
        covered = _covered(items)
        rec = {
            "record_id": f"ACC-{key}",
            "scope_type": "FINDING_SCOPE",
            "scope_identifier": key,
            "domain": dec.get("domain"),
            "classification_code": dec.get("classification_code"),
            "accepted_by": actor,
            "rationale": rationale,
            "accepted_at": now_iso,
            "expires_at": _parse_future_utc(dec.get("expires_at", ""), f"expires_at for {key}", now),
            "evidence_digest_bound": digest,
            "urn_set_digest": compute_urn_set_digest(covered),
            "matched_findings_count": len(covered),
            "covered_findings": covered,
        }
        records.append(DriftAcceptanceRecordSchema.model_validate(rec).model_dump())

    acks: list[dict[str, Any]] = []
    seen = set()
    for dec in acknowledgments:
        key = f"{dec.get('domain')}:{dec.get('classification_code')}"
        if key in seen:
            raise ReviewDecisionError(f"Duplicate acknowledgment decision for scope {key}.")
        seen.add(key)
        items = ack_groups.get(key)
        if not items:
            raise ReviewDecisionError(f"Scope {key} has no live unverified findings to acknowledge; reload the review plan.")
        _check_pinned(key, dec, items)
        category = dec.get("limitation_category")
        if category not in GATING_LIMITATION_CATEGORIES.get(dec.get("domain"), []):
            raise ReviewDecisionError(f"Limitation category {category!r} is not accepted for domain {dec.get('domain')!r}.")
        rationale = (dec.get("rationale") or "").strip()
        if not rationale:
            raise ReviewDecisionError(f"Acknowledgment for scope {key} needs a rationale.")
        expires = dec.get("expires_at")
        ack = {
            "record_id": f"ACK-{key}",
            "domain": dec.get("domain"),
            "limitation_category": category,
            "classification_code": dec.get("classification_code"),
            "matched_findings_count": len(items),
            "urn_set_digest": compute_urn_set_digest(_covered(items)),
            "acknowledged_by": actor,
            "rationale": rationale,
            "acknowledged_at": now_iso,
            "expires_at": _parse_future_utc(expires, f"expires_at for {key}", now) if expires else None,
            "evidence_digest_bound": digest,
        }
        acks.append(EvidenceAcknowledgmentSchema.model_validate(ack).model_dump())

    return records, acks
