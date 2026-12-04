"""Drift task list: turns review-plan scopes into work items an operator can claim.

A task is one scope (domain + classification). Its status is derived from the live plan:
OPEN (nobody has claimed it), CLAIMED (someone is on it) or RESOLVED (claimed, but the
scope is gone from the latest audit). Nothing is marked done by hand.
"""
from __future__ import annotations

from typing import Any

MAX_SAMPLES_IN_PROMPT = 10

# Guidance per classification, written for the agent that will do the fix.
_GUIDANCE: dict[str, str] = {
    "MISSING_FROM_GATEWAY": (
        "The caller uses an HTTP endpoint that the gateway does not route. Either add the route "
        "to the gateway definition, or change the caller to an endpoint that exists."
    ),
    "HARDCODED_IP": "Replace the hardcoded IP address with the configured host or environment variable.",
    "LIVE_TABLE_MISSING": (
        "The code uses a table that is missing from the live database. Check whether the migration "
        "that creates it has run on that database. If the table is obsolete, remove the reference."
    ),
    "LIVE_COLUMN_MISSING": (
        "The code uses a column that is missing from the live table. Check whether the migration "
        "that adds it has run. If the column is obsolete, remove the reference."
    ),
    "CORRELATED_PERSISTENCE_FAULT_RISK": (
        "Several services depend on the same table that is currently broken, so a fault would hit "
        "them together. Confirm the table and its owner, then fix the table or the dependency."
    ),
    "UNRESOLVED_DATABASE_DEPENDENCY_RISK": (
        "The analyzer cannot confirm that these database dependencies exist. Verify each one against "
        "the live database and fix or document it."
    ),
    "TYPE_DRIFT_COMPATIBLE_WITH_CAVEAT": (
        "A column type differs between code and database but is compatible. Confirm the difference is "
        "safe, and align the types if it is not."
    ),
    "UNVERIFIED_EXPRESSION": (
        "The analyzer could not resolve a dynamic URL, so the real path is unknown. Confirm the real "
        "path by reading the code. Do not change code only to satisfy the analyzer."
    ),
}
_DEFAULT_GUIDANCE = "Inspect each example, find the root cause, and fix it."
_GUIDANCE.update({
    "PATH_MISSING": (
        "An agent doc links to or names a file that does not exist. If the file was renamed or moved, "
        "update the doc to the real path. If it was deleted on purpose, remove the reference. "
        "Do not create the missing file just to satisfy the link. Only edit the doc that is named."
    ),
    "REPO_COUNT_MISMATCH": (
        "An agent doc states a number of Git repositories that does not match the folder. Update the number "
        "in the doc to the real count, or list the repositories by name so the count cannot drift again."
    ),
})

_CONSTRAINTS = (
    "- Work on a new git branch. Do not commit to main.\n"
    "- Change only what this task needs. Do not reformat or refactor unrelated code.\n"
    "- Do not run destructive database commands, and do not touch production data.\n"
    "- If a finding cannot be fixed safely, say so and explain why. Do not hide it.\n"
    "- At the end, list the files you changed and the checks you ran, and say which ones you did not run."
)


def build_task_prompt(task: dict[str, Any], workspace_name: str) -> str:
    """Self-contained instructions an agent can act on without the Cockpit UI."""
    samples = task["samples"][:MAX_SAMPLES_IN_PROMPT]
    sample_lines = "\n".join(
        f"- {s.get('title', '')} (resource: {s.get('resource') or 'unknown'}, severity: {s.get('severity', '?')})"
        for s in samples
    ) or "- (no examples recorded)"
    more = task["findings_count"] - len(samples)
    if more > 0:
        sample_lines += f"\n- ...and {more} more (see the Drift Findings tab in the Cockpit)"
    resources = ", ".join(task["resources"]) or "unknown"
    guidance = _GUIDANCE.get(task["classification_code"], _DEFAULT_GUIDANCE)
    return (
        f'Task: fix drift scope {task["scope_key"]} in workspace "{workspace_name}".\n\n'
        f"Problem: {task['findings_count']} finding(s) of type {task['classification_code']} "
        f"in domain {task['domain']}.\n"
        f"Affected resources: {resources}\n\n"
        f"Examples:\n{sample_lines}\n\n"
        f"What to do: {guidance}\n\n"
        f"Constraints:\n{_CONSTRAINTS}\n"
    )


def _base_task(scope: dict[str, Any], kind: str | None) -> dict[str, Any]:
    return {
        "scope_key": scope["scope_key"],
        "kind": kind,  # ACCEPT | ACKNOWLEDGE | None once the scope is gone
        "domain": scope["domain"],
        "classification_code": scope["classification_code"],
        "findings_count": scope["findings_count"],
        "resources": scope.get("resources", []),
        "tables": scope.get("tables", []),
        "samples": scope.get("samples", []),
        "allowed_limitation_categories": scope.get("allowed_limitation_categories", []),
    }


def build_task_list(
    plan: dict[str, Any],
    claims: list[dict[str, Any]],
    workspace_name: str,
) -> dict[str, Any]:
    """Join the live review plan with stored claims.

    `claims` items carry scope_key, claimed_by and claimed_at (ISO string).
    """
    claim_by_scope = {c["scope_key"]: c for c in claims}
    tasks: list[dict[str, Any]] = []
    for kind, key in (("ACCEPT", "acceptance_scopes"), ("ACKNOWLEDGE", "acknowledgment_scopes"), ("DOC_FIX", "doc_scopes")):
        for scope in plan.get(key, []):
            task = _base_task(scope, kind)
            task["prompt"] = build_task_prompt(task, workspace_name)
            claim = claim_by_scope.get(scope["scope_key"])
            task["status"] = "CLAIMED" if claim else "OPEN"
            task["claimed_by"] = claim["claimed_by"] if claim else None
            task["claimed_at"] = claim["claimed_at"] if claim else None
            tasks.append(task)

    live_keys = {t["scope_key"] for t in tasks}
    for claim in claims:
        if claim["scope_key"] in live_keys:
            continue
        domain, _, code = claim["scope_key"].partition(":")
        scope = {"scope_key": claim["scope_key"], "domain": domain, "classification_code": code, "findings_count": 0}
        task = _base_task(scope, None)
        task["prompt"] = None
        task["status"] = "RESOLVED"
        task["claimed_by"] = claim["claimed_by"]
        task["claimed_at"] = claim["claimed_at"]
        tasks.append(task)

    # Related: another live task names one of the same database tables.
    # Derived: a COMPOSITE scope is a consequence of database/HTTP findings, so it sorts after them.
    for task in tasks:
        task["derived"] = task["domain"] == "COMPOSITE"
        task["related"] = sorted(
            other["scope_key"]
            for other in tasks
            if other is not task and other["kind"] and task["tables"] and set(task["tables"]) & set(other["tables"])
        )

    # Parent: a derived task hangs under the first root-cause task it shares a table with
    # (sorted scope_key order, so the choice is deterministic). Roots are non-derived live tasks.
    roots = {t["scope_key"] for t in tasks if t["kind"] and not t["derived"]}
    by_key = {t["scope_key"]: t for t in tasks}
    for task in tasks:
        task["parent"] = None
        task["children"] = []
    for task in tasks:
        if not task["derived"] or not task["kind"]:
            continue
        parent = next((key for key in task["related"] if key in roots), None)
        if parent is not None:
            task["parent"] = parent
            by_key[parent]["children"].append(task["scope_key"])

    order = {"CLAIMED": 0, "OPEN": 1, "RESOLVED": 2}
    tasks.sort(key=lambda t: (order[t["status"]], t["derived"], t["scope_key"]))
    return {
        "workspace_id": plan.get("workspace_id"),
        "evidence_digest": plan.get("evidence_digest"),
        "hard_blockers": plan.get("hard_blockers", []),
        "tasks": tasks,
        "counts": {status: sum(1 for t in tasks if t["status"] == status) for status in order},
    }
