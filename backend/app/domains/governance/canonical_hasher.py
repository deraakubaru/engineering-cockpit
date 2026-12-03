"""
Canonical Baseline Hasher (CCBH-1) Implementation.
Aligned with ADR-059, ADR-060, and Phase H2.5-B.3.3.

Provides:
- Unconditional Unicode NFC normalization and key collision detection.
- Pre- and post-quantization negative zero rejection for Decimal types.
- Deterministic collection sorting with unique tie-breakers.
- Exact 7-step canonical URN digest calculation using compact JSON arrays.
- Comprehensive structural schema validation before sorting and hashing.
- Type validation asserting no Decimal/float/unsupported types remain prior to JSON serialization.
"""
from __future__ import annotations

import copy
import hashlib
import json
import unicodedata
from decimal import Decimal, ROUND_HALF_EVEN
from typing import Any


class CanonicalHashCollisionError(ValueError):
    """Raised when distinct dictionary keys collide after Unicode NFC normalization."""
    pass


class DuplicateURNAcceptanceError(ValueError):
    """Raised when duplicate finding_urns exist within a single acceptance record."""
    pass


class StructuralValidationError(ValueError):
    """Raised when a candidate baseline preimage fails structural or schema validation."""
    pass


# Canonical Taxonomy Enums
VALID_SEVERITIES = frozenset({"CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"})
# UNVERIFIED is emitted by the unified classifier and handled by baseline gating;
# without it, digests over unverified scopes could never be computed.
VALID_CONFIDENCES = frozenset({"CONFIRMED", "NEEDS_REVIEW", "UNSUPPORTED", "UNVERIFIED"})
VALID_RELATIONSHIP_TYPES = frozenset({"DEPENDS_ON", "EXPOSES", "HOSTED_ON", "MEMBER_OF"})
VALID_ASSOCIATION_TYPES = frozenset({"PRIMARY", "SHARED", "ENVIRONMENT", "DATABASE", "GATEWAY"})
VALID_SCOPE_TYPES = frozenset({"CLASSIFICATION_SCOPE", "FINDING_SCOPE"})

REQUIRED_PREIMAGE_KEYS = frozenset({
    "algorithm",
    "anchor_resource_id",
    "captured_at",
    "config_type",
    "domain_evidence_hashes",
    "drift_acceptance_records",
    "evidence_acknowledgments",
    "governance_summary",
    "integrity_score",
    "revision_number",
    "schema_version",
    "scoped_edges",
    "scoped_resources",
    "unified_evidence_digest",
    "workspace_id",
})


def canonicalize_unicode_nfc_recursive(obj: Any) -> Any:
    """
    Recursively normalize all strings and dictionary keys to Unicode NFC.
    Rejects dictionary key collisions unconditionally.
    Converts finite Decimals to 4-decimal strings, rejecting negative zero pre- and post-quantization.
    Rejects raw floats and non-finite numbers.
    """
    if isinstance(obj, str):
        return unicodedata.normalize("NFC", obj)
    elif isinstance(obj, Decimal):
        if not obj.is_finite():
            raise ValueError(f"Non-finite Decimal rejected: {obj}")
        # Pre-quantization negative zero check
        if obj.is_zero() and (str(obj).startswith("-") or obj.as_tuple().sign == 1):
            raise ValueError("Negative zero rejected before quantization")

        quantized = obj.quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)

        # Post-quantization negative zero check (e.g. -0.00001 -> -0.0000)
        if quantized.is_zero() and (str(quantized).startswith("-") or quantized.as_tuple().sign == 1):
            raise ValueError("Negative zero rejected post-quantization")

        return f"{quantized:.4f}"
    elif isinstance(obj, float):
        raise TypeError("Raw float forbidden in CCBH-1 preimage; use Decimal or formatted string")
    elif isinstance(obj, dict):
        normalized_dict: dict[str, Any] = {}
        for k, v in obj.items():
            if not isinstance(k, str):
                raise TypeError(f"Dictionary key must be string, got {type(k).__name__}")
            norm_k = unicodedata.normalize("NFC", k)
            if norm_k in normalized_dict:
                raise CanonicalHashCollisionError(
                    f"NFC dictionary key collision detected for normalized key '{norm_k}'"
                )
            normalized_dict[norm_k] = canonicalize_unicode_nfc_recursive(v)
        return normalized_dict
    elif isinstance(obj, list):
        return [canonicalize_unicode_nfc_recursive(item) for item in obj]
    elif isinstance(obj, (int, bool)) or obj is None:
        return obj
    else:
        raise TypeError(f"Unsupported data type in CCBH-1 preimage: {type(obj).__name__}")


def compute_urn_set_digest(covered_findings: list[dict[str, str]]) -> str:
    """
    Compute deterministic SHA-256 over verified unique covered findings.
    
    Exact 7-step procedure:
    1. NFC-normalize all string attributes.
    2. Validate URN format, severity enum, and confidence enum.
    3. Reject duplicate URNs (DuplicateURNAcceptanceError).
    4. Sort findings by tuple (finding_urn, severity, confidence).
    5. Encode each tuple as compact canonical JSON UTF-8 array [urn, severity, confidence].
    6. Join with '\\n', without trailing newline.
    7. Compute SHA-256 digest hex string.
    """
    if not isinstance(covered_findings, list):
        raise StructuralValidationError(f"'covered_findings' must be a list, got {type(covered_findings).__name__}")

    urns = set()
    validated_tuples: list[tuple[str, str, str]] = []

    for f in covered_findings:
        if not isinstance(f, dict):
            raise StructuralValidationError(f"Covered finding item must be dict, got {type(f).__name__}")

        raw_urn = f.get("finding_urn")
        raw_sev = f.get("severity")
        raw_conf = f.get("confidence")

        if not raw_urn or not isinstance(raw_urn, str):
            raise StructuralValidationError(f"Invalid finding_urn: {raw_urn}")

        # Step 1: NFC Normalize
        urn = unicodedata.normalize("NFC", raw_urn)
        sev = unicodedata.normalize("NFC", str(raw_sev)) if raw_sev is not None else ""
        conf = unicodedata.normalize("NFC", str(raw_conf)) if raw_conf is not None else ""

        # Step 2: Validate formats & enums
        if not urn.startswith("urn:cockpit:drift:"):
            raise StructuralValidationError(f"Finding URN does not follow canonical format: {urn}")
        if sev not in VALID_SEVERITIES:
            raise StructuralValidationError(f"Invalid severity '{sev}' in covered finding {urn}")
        if conf not in VALID_CONFIDENCES:
            raise StructuralValidationError(f"Invalid confidence '{conf}' in covered finding {urn}")

        # Step 3: Reject duplicate URN
        if urn in urns:
            raise DuplicateURNAcceptanceError(f"Duplicate finding_urn in covered_findings: {urn}")
        urns.add(urn)

        validated_tuples.append((urn, sev, conf))

    # Step 4: Sort findings by tuple (finding_urn, severity, confidence)
    sorted_tuples = sorted(validated_tuples, key=lambda t: (t[0], t[1], t[2]))

    # Step 5: Encode each tuple as compact canonical JSON UTF-8 array
    encoded_lines = [
        json.dumps([t[0], t[1], t[2]], separators=(",", ":"), ensure_ascii=False)
        for t in sorted_tuples
    ]

    # Step 6: Join with '\n', without trailing newline
    canonical_text = "\n".join(encoded_lines)

    # Step 7: Compute SHA-256 hex digest
    return hashlib.sha256(canonical_text.encode("utf-8")).hexdigest()


def validate_ccbh1_preimage_structure(preimage: dict[str, Any]) -> None:
    """
    Validate complete structural schema before collection sorting or serialization.
    Enforces all required top-level and nested fields, collection types, and unique tie-breakers.
    """
    if not isinstance(preimage, dict):
        raise StructuralValidationError(f"Preimage must be a dict, got {type(preimage).__name__}")

    # 1. Top-Level Required Keys
    missing_keys = [k for k in REQUIRED_PREIMAGE_KEYS if preimage.get(k) is None]
    if missing_keys:
        raise StructuralValidationError(f"Preimage missing required top-level keys: {sorted(missing_keys)}")

    # 2. Type and Value Assertions
    if preimage["algorithm"] != "CCBH-1":
        raise StructuralValidationError(f"Algorithm must be 'CCBH-1', got '{preimage['algorithm']}'")
    if preimage["config_type"] != "HARNESS_BASELINE":
        raise StructuralValidationError(f"config_type must be 'HARNESS_BASELINE', got '{preimage['config_type']}'")
    if preimage["schema_version"] != "1.0.0":
        raise StructuralValidationError(f"schema_version must be '1.0.0', got '{preimage['schema_version']}'")
    if not isinstance(preimage["revision_number"], int) or preimage["revision_number"] < 1:
        raise StructuralValidationError(f"revision_number must be positive int, got {preimage['revision_number']}")
    if not isinstance(preimage["domain_evidence_hashes"], dict):
        raise StructuralValidationError("domain_evidence_hashes must be a dict")
    if not isinstance(preimage["governance_summary"], dict):
        raise StructuralValidationError("governance_summary must be a dict")
    if not isinstance(preimage["scoped_edges"], list):
        raise StructuralValidationError("scoped_edges must be a list")
    if not isinstance(preimage["scoped_resources"], list):
        raise StructuralValidationError("scoped_resources must be a list")
    if not isinstance(preimage["drift_acceptance_records"], list):
        raise StructuralValidationError("drift_acceptance_records must be a list")
    if not isinstance(preimage["evidence_acknowledgments"], list):
        raise StructuralValidationError("evidence_acknowledgments must be a list")

    # 3. Scoped Edges Uniqueness and Required Fields
    edge_ids = set()
    for e in preimage["scoped_edges"]:
        if not isinstance(e, dict):
            raise StructuralValidationError(f"scoped_edge entry must be dict, got {type(e).__name__}")
        eid = e.get("relationship_id")
        if not eid or not isinstance(eid, str):
            raise StructuralValidationError(f"Invalid or missing relationship_id in scoped_edges: {eid}")
        if eid in edge_ids:
            raise StructuralValidationError(f"Duplicate relationship_id in scoped_edges: {eid}")
        edge_ids.add(eid)

        for req in ["consumer_canonical_name", "relationship_type", "target_canonical_name", "consumer_resource_id", "target_resource_id"]:
            if not e.get(req) or not isinstance(e[req], str):
                raise StructuralValidationError(f"Missing or invalid field '{req}' in scoped_edge {eid}")

    # 4. Scoped Resources Uniqueness and Required Fields
    res_ids = set()
    for r in preimage["scoped_resources"]:
        if not isinstance(r, dict):
            raise StructuralValidationError(f"scoped_resource entry must be dict, got {type(r).__name__}")
        rid = r.get("resource_id")
        if not rid or not isinstance(rid, str):
            raise StructuralValidationError(f"Invalid or missing resource_id in scoped_resources: {rid}")
        if rid in res_ids:
            raise StructuralValidationError(f"Duplicate resource_id in scoped_resources: {rid}")
        res_ids.add(rid)

        for req in ["canonical_name", "resource_type", "association_type"]:
            if not r.get(req) or not isinstance(r[req], str):
                raise StructuralValidationError(f"Missing or invalid field '{req}' in scoped_resource {rid}")

    # 5. Drift Acceptance Records Uniqueness and Verification
    record_ids = set()
    for rec in preimage["drift_acceptance_records"]:
        if not isinstance(rec, dict):
            raise StructuralValidationError(f"drift_acceptance_record must be dict, got {type(rec).__name__}")
        rec_id = rec.get("record_id")
        if not rec_id or not isinstance(rec_id, str):
            raise StructuralValidationError(f"Invalid or missing record_id in acceptance records: {rec_id}")
        if rec_id in record_ids:
            raise StructuralValidationError(f"Duplicate record_id in acceptance records: {rec_id}")
        record_ids.add(rec_id)

        for req in ["scope_type", "scope_identifier", "accepted_by", "rationale", "accepted_at", "expires_at", "evidence_digest_bound", "covered_findings"]:
            if req not in rec:
                raise StructuralValidationError(f"Missing required field '{req}' in acceptance record {rec_id}")

        covered = rec.get("covered_findings", [])
        if not isinstance(covered, list):
            raise StructuralValidationError(f"'covered_findings' must be list in acceptance record {rec_id}")

        matched_count = rec.get("matched_findings_count")
        if matched_count is not None and matched_count != len(covered):
            raise StructuralValidationError(
                f"matched_findings_count ({matched_count}) does not match len(covered_findings) ({len(covered)}) in {rec_id}"
            )

        # Validate URN set digest matches covered_findings
        expected_urn_digest = compute_urn_set_digest(covered)
        stored_urn_digest = rec.get("urn_set_digest")
        if stored_urn_digest and stored_urn_digest != expected_urn_digest:
            raise StructuralValidationError(
                f"urn_set_digest mismatch in record {rec_id}: stored '{stored_urn_digest}' != computed '{expected_urn_digest}'"
            )

    # 6. Evidence Acknowledgments Uniqueness and Required Fields
    ack_ids = set()
    for a in preimage["evidence_acknowledgments"]:
        if not isinstance(a, dict):
            raise StructuralValidationError(f"evidence_acknowledgment must be dict, got {type(a).__name__}")
        aid = a.get("record_id")
        if not aid or not isinstance(aid, str):
            raise StructuralValidationError(f"Invalid or missing record_id in acknowledgments: {aid}")
        if aid in ack_ids:
            raise StructuralValidationError(f"Duplicate record_id in acknowledgments: {aid}")
        ack_ids.add(aid)

        for req in ["domain", "limitation_category", "acknowledged_by", "rationale", "acknowledged_at", "evidence_digest_bound"]:
            if not a.get(req) or not isinstance(a[req], str):
                raise StructuralValidationError(f"Missing or invalid field '{req}' in acknowledgment {aid}")


def validate_and_sort_acceptance_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Deterministically sort acceptance records and their nested covered_findings.
    Requires that validate_ccbh1_preimage_structure has already validated fields and unique URNs.
    """
    sorted_records = []
    for raw_rec in records:
        rec = copy.deepcopy(raw_rec)
        covered = rec.get("covered_findings", [])
        
        # Sort nested covered_findings deterministically by 3-tuple (finding_urn, severity, confidence)
        rec["covered_findings"] = sorted(
            covered,
            key=lambda f: (f["finding_urn"], f["severity"], f["confidence"])
        )
        rec["urn_set_digest"] = compute_urn_set_digest(covered)
        sorted_records.append(rec)

    # Sort top-level acceptance records by 4-tuple with record_id as tie-breaker
    return sorted(
        sorted_records,
        key=lambda a: (a["scope_type"], a["scope_identifier"], a.get("finding_urn") or "", a["record_id"])
    )


def sort_canonical_collections(normalized: dict[str, Any]) -> dict[str, Any]:
    """
    Sort all collections in normalized preimage using mandatory unique tie-breakers.
    """
    # 1. Scoped edges: sorted by 4-tuple with relationship_id as unique tie-breaker
    normalized["scoped_edges"] = sorted(
        normalized.get("scoped_edges", []),
        key=lambda e: (
            e["consumer_canonical_name"],
            e["relationship_type"],
            e["target_canonical_name"],
            e["relationship_id"],
        )
    )

    # 2. Scoped resources: sorted by resource_id
    normalized["scoped_resources"] = sorted(
        normalized.get("scoped_resources", []),
        key=lambda r: r["resource_id"]
    )

    # 3. Drift acceptance records (with nested covered_findings sorting)
    normalized["drift_acceptance_records"] = validate_and_sort_acceptance_records(
        normalized.get("drift_acceptance_records", [])
    )

    # 4. Evidence acknowledgments: sorted by 3-tuple with record_id as unique tie-breaker
    normalized["evidence_acknowledgments"] = sorted(
        normalized.get("evidence_acknowledgments", []),
        key=lambda a: (a["domain"], a["limitation_category"], a["record_id"])
    )

    # 5. Domain evidence hashes: sorted by domain key
    normalized["domain_evidence_hashes"] = {
        k: normalized["domain_evidence_hashes"][k]
        for k in sorted(normalized.get("domain_evidence_hashes", {}).keys())
    }

    return normalized


def assert_no_unsupported_types_recursive(obj: Any, path: str = "preimage") -> None:
    """
    Strictly assert that no Decimal, float, or unhandled objects remain prior to JSON serialization.
    Only primitives (dict, list, str, int, bool, None) are permitted.
    """
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str):
                raise TypeError(f"Non-string dictionary key at {path}: {type(k).__name__}")
            assert_no_unsupported_types_recursive(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, elem in enumerate(obj):
            assert_no_unsupported_types_recursive(elem, f"{path}[{i}]")
    elif isinstance(obj, (str, int, bool)) or obj is None:
        pass
    else:
        raise TypeError(f"Disallowed type '{type(obj).__name__}' remains at {path}: {obj}")


def compute_ccbh1_snapshot_hash(raw_payload: dict[str, Any]) -> str:
    """
    Compute bit-exact CCBH-1 SHA-256 snapshot hash.
    
    Pipeline:
    1. Construct canonical preimage dictionary with 'algorithm': 'CCBH-1'.
    2. Structural & schema validation (REQUIRED_PREIMAGE_KEYS, types, unique tie-breakers).
    3. Recursive Unicode NFC normalization & unconditional key collision detection.
    4. Numeric Decimal quantization (pre- and post-quantization negative zero rejection).
    5. Deterministic collection sorting (top-level collections and nested covered_findings).
    6. Assertion of zero remaining Decimals/floats/unsupported types.
    7. Compact UTF-8 JSON serialization (sort_keys=True, separators=(',', ':'), ensure_ascii=False).
    8. SHA-256 digest computation.
    """
    # 1. Construct canonical preimage dictionary
    preimage = {
        "algorithm": "CCBH-1",
        "anchor_resource_id": raw_payload.get("anchor_resource_id"),
        "captured_at": raw_payload.get("captured_at"),
        "config_type": "HARNESS_BASELINE",
        "domain_evidence_hashes": raw_payload.get("domain_evidence_hashes"),
        "drift_acceptance_records": raw_payload.get("drift_acceptance_records", []),
        "evidence_acknowledgments": raw_payload.get("evidence_acknowledgments", []),
        "governance_summary": raw_payload.get("governance_summary"),
        "integrity_score": raw_payload.get("integrity_score"),
        "revision_number": raw_payload.get("revision_number"),
        "schema_version": "1.0.0",
        "scoped_edges": raw_payload.get("scoped_edges", []),
        "scoped_resources": raw_payload.get("scoped_resources", []),
        "unified_evidence_digest": raw_payload.get("unified_evidence_digest"),
        "workspace_id": raw_payload.get("workspace_id"),
    }

    # 2. Structural & schema validation
    validate_ccbh1_preimage_structure(preimage)

    # 3 & 4. Recursive Unicode NFC Normalization & Strict Decimal Quantization
    normalized = canonicalize_unicode_nfc_recursive(preimage)

    # 5. Deterministic Collection Sorting (top-level and nested)
    sorted_preimage = sort_canonical_collections(normalized)

    # 6. Type Assertion: Ensure no Decimal or float remains
    assert_no_unsupported_types_recursive(sorted_preimage)

    # 7. Compact UTF-8 JSON serialization
    canonical_json_bytes = json.dumps(
        sorted_preimage,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")

    # 8. SHA-256 Digest
    return hashlib.sha256(canonical_json_bytes).hexdigest()


def compute_decommission_target_digest(
    workspace_id: str,
    anchor_resource_id: str,
    legacy_config_id: str,
    revision_number: int,
    snapshot_hash: str,
    challenge_nonce: str,
    issued_at_iso: str,
) -> str:
    """
    H2.5-D.2.3.13 §7: Compute the canonical Target Identity Digest for legacy baseline decommission.
    Framed Preimage:
    COCKPIT_DECOM_V1:<len_ws>:<ws>:<len_anchor>:<anchor>:<len_cfg>:<cfg>:<rev>:<hash_lower>:<nonce>:<issued_at_iso>
    """
    ws = str(workspace_id).strip().lower()
    anchor = str(anchor_resource_id).strip().lower()
    cfg = str(legacy_config_id).strip().lower()
    rev = str(int(revision_number))
    shash = str(snapshot_hash).strip().lower()
    nonce = str(challenge_nonce).strip().lower()
    issued = str(issued_at_iso).strip()

    preimage = f"COCKPIT_DECOM_V1:{len(ws)}:{ws}:{len(anchor)}:{anchor}:{len(cfg)}:{cfg}:{rev}:{shash}:{nonce}:{issued}"
    return hashlib.sha256(preimage.encode("utf-8")).hexdigest()

