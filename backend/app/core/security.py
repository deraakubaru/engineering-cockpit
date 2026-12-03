"""
Security, Action Risk Classification, and Secret Sanitization.
Aligned with Blueprint Section 9, ADR-021 (Hybrid Control Model), and ADR-034 (Secret Sanitization).
"""
import re
from enum import Enum
from typing import Any


class ActionRiskLevel(str, Enum):
    """ADR-021 Canonical 5-Tier Action Risk Classification."""
    READ_ONLY = "READ_ONLY"      # e.g., Inspect Repository, View Logs
    SAFE = "SAFE"                # e.g., Open Repository in Explorer/IDE
    CONTROLLED = "CONTROLLED"    # e.g., Start Approved Service, Checkout Branch, Run Test
    CONFIRMED = "CONFIRMED"      # e.g., Restart/Stop Active Service, Rollback Config
    RESTRICTED = "RESTRICTED"    # e.g., Execute Arbitrary Script, Kill Unowned External Process


# Canonical mapping of actions to risk levels (ADR-021)
ACTION_RISK_REGISTRY: dict[str, ActionRiskLevel] = {
    "repository.inspect": ActionRiskLevel.READ_ONLY,
    "git.diff_inspect": ActionRiskLevel.READ_ONLY,
    "service.inspect": ActionRiskLevel.READ_ONLY,
    "monitoring.reconcile": ActionRiskLevel.READ_ONLY,
    "repository.open": ActionRiskLevel.SAFE,
    "workspace.scan": ActionRiskLevel.SAFE,
    "workspace.create": ActionRiskLevel.CONTROLLED,
    "workspace.update": ActionRiskLevel.CONTROLLED,
    "workspace.archive": ActionRiskLevel.CONFIRMED,
    "workspace.delete": ActionRiskLevel.CONFIRMED,
    "workspace.assign_resource": ActionRiskLevel.CONTROLLED,
    "workspace.remove_resource": ActionRiskLevel.CONTROLLED,
    "alert.acknowledge": ActionRiskLevel.SAFE,
    "alert.resolve": ActionRiskLevel.SAFE,
    "alert.add_note": ActionRiskLevel.SAFE,
    "system.backup": ActionRiskLevel.SAFE,
    "system.backup_verify": ActionRiskLevel.SAFE,
    "registry.confirm_candidate": ActionRiskLevel.CONTROLLED,
    "registry.archive_resource": ActionRiskLevel.CONFIRMED,
    "system.restore": ActionRiskLevel.CONFIRMED,
    "service.start": ActionRiskLevel.CONTROLLED,
    "service.stop": ActionRiskLevel.CONFIRMED,
    "service.restart": ActionRiskLevel.CONFIRMED,
    "profile.start": ActionRiskLevel.CONTROLLED,
    "profile.stop": ActionRiskLevel.CONFIRMED,
    "test.run": ActionRiskLevel.CONTROLLED,
    "quality.preflight": ActionRiskLevel.CONTROLLED,
    "quality.preflight_cancel": ActionRiskLevel.SAFE,
    "sql_portability.lint": ActionRiskLevel.READ_ONLY,
    "adapter.register_custom": ActionRiskLevel.CONTROLLED,
    "session.create_or_sync": ActionRiskLevel.SAFE,
    "session.attach_evidence": ActionRiskLevel.SAFE,
    "session.export_handoff": ActionRiskLevel.SAFE,
    "agent.generate_task_brief": ActionRiskLevel.READ_ONLY,
    "mcp.tool_call": ActionRiskLevel.READ_ONLY,
    "config.create_revision": ActionRiskLevel.CONTROLLED,
    "config.rollback": ActionRiskLevel.CONFIRMED,
    "baseline.legacy_preview": ActionRiskLevel.READ_ONLY,
    "baseline.legacy_challenge": ActionRiskLevel.CONTROLLED,
    "baseline.legacy_decommission": ActionRiskLevel.CONFIRMED,
    "logs.inspect": ActionRiskLevel.READ_ONLY,
    "runtime.healthcheck": ActionRiskLevel.READ_ONLY,
    "script.execute_arbitrary": ActionRiskLevel.RESTRICTED,
    "process.kill_external": ActionRiskLevel.RESTRICTED,
}

# Ratified Domain G Governance & Configuration Permissions (ADR-060 / Decision D2)
PERMISSION_CONFIG_MUTATE = "config:mutate"
PERMISSION_CONFIG_ROLLBACK = "config:rollback"
PERMISSION_BASELINE_LEGACY_DECOMMISSION = "baseline:legacy:decommission"

PERMISSION_BASELINE_CANDIDATE_CREATE = "baseline:candidate:create"
PERMISSION_BASELINE_PROMOTE = "baseline:promote"
PERMISSION_BASELINE_DEACTIVATE = "baseline:deactivate"


SENSITIVE_KEY_PATTERN = re.compile(
    r"(secret|password|passwd|token|api[_-]?key|private[_-]?key|credential|auth|jwt)",
    re.IGNORECASE,
)

SENSITIVE_FILE_NAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    ".env.prod",
    ".env.remote_backup",
    ".env.sandbox",
    "id_rsa",
    "id_ed25519",
    "oauth-sandbox-private.key",
    "credentials.json",
    "secrets.yaml",
    "secrets.json",
}


def sanitize_payload(data: Any) -> Any:
    """
    ADR-034: Recursively redact sensitive keys/values so credentials never leak
    into UI responses, logs, telemetry snapshots, or audit trails.
    """
    if isinstance(data, dict):
        sanitized = {}
        for k, v in data.items():
            if SENSITIVE_KEY_PATTERN.search(str(k)):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = sanitize_payload(v)
        return sanitized
    if isinstance(data, list):
        return [sanitize_payload(item) for item in data]
    if isinstance(data, str) and len(data) > 12:
        # Redact bearer tokens or inline connection strings with passwords
        data = re.sub(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", r"\1[REDACTED]", data)
        data = re.sub(r"(://[^:/\s]+:)([^@/\s]+)(@)", r"\1[REDACTED]\3", data)
    return data


def classify_action_risk(action_name: str) -> ActionRiskLevel:
    """Return the canonical risk level for an action, defaulting unknown actions to RESTRICTED."""
    return ACTION_RISK_REGISTRY.get(action_name, ActionRiskLevel.RESTRICTED)

