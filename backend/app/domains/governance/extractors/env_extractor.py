"""
Domain G — Phase H2.3-B: Environment Contract Extractor & Drift Comparator.
Aligned with ADR-059 (Contract-Centric Mapping), ADR-060 (Drift Baseline Lifecycle),
H2.0 Architecture Specification, and H2.3-A Readiness Audit with Ratified Safeguards.

Key Architectural Guarantees Enforced:
1. Scope Bounded: Strictly evaluates the 9 active Domain G harness repositories
   (web-daily + 8 backend services). Ancillary repositories are excluded from drift findings.
2. Source Availability vs Variable Drift Isolation: Missing configuration files are evaluated
   at the source level (SOURCE_UNAVAILABLE / DOCUMENTATION_ABSENT) and never produce cascades
   of artificial per-variable missing findings.
3. Strict Secret Safety: Zero plaintext secret values are ever exposed in API responses, logs,
   exceptions, findings, or evidence hashes. Raw secret strings are dropped from evidence objects.
4. Secret State Evaluation: Sensitive variables are evaluated strictly on Population State
   (POPULATED | EMPTY | PLACEHOLDER), never on plaintext equality.
5. Dual-Stage Sensitivity Detection: Name-based detection is the primary signal; explicit
   whitelists eliminate false positives (e.g. DB_FOREIGN_KEYS); entropy detection is advisory only.
6. Separation of Contract vs Observation: Primary contract is .env.sandbox <-> .env.example <->
   central template. Active local .env is reported strictly as secondary runtime observation.
7. Central Template Divergence: Evaluated under TEMPLATE_DIVERGENCE (MEDIUM/LOW severity),
   distinct from code-level documentation drift.
8. Deterministic Hashing: Evidence hash is computed over canonical, secret-safe metadata.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any
from sqlalchemy.orm import Session

from app.db.models import (
    Resource,
    Workspace,
    WorkspaceResource,
    ResourceRelationship,
)

# Canonical 9 active harness repositories in Domain G (H2.3-A Decision 1)
ACTIVE_HARNESS_REPOSITORIES: set[str] = {
    "web-daily",
    "backend-operational-daily",
    "backend-pos-daily",
    "backend-logistic-daily",
    "backend-finance-daily",
    "backend-marketing-daily",
    "backend-wms-daily",
    "backend-audit",
    "backend-it-daily",
}

# Known Central Sandbox Templates directory
DEFAULT_SANDBOX_TEMPLATES_DIR = Path("C:/laragon/www/local-sandbox/env-templates")

# Sensitive variable keyword patterns (Stage 1 primary signal)
SENSITIVE_KEYWORD_PATTERNS = [
    r"password", r"secret", r"private_key", r"auth_key", r"api_key",
    r"app_key", r"token", r"credential", r"jwt", r"encryption_key",
    r"webhook_secret", r"client_secret", r"client_key", r"access_key",
    r"passphrase", r"cert_key",
]
_SENSITIVE_REGEX = re.compile("|".join(SENSITIVE_KEYWORD_PATTERNS), re.IGNORECASE)

# Explicit Whitelist for non-sensitive variables containing matching substrings (False-Positive Prevention)
NON_SENSITIVE_WHITELIST: set[str] = {
    "DB_FOREIGN_KEYS",
    "CACHE_KEY_PREFIX",
    "SESSION_SECURE_COOKIE",
    "BCRYPT_ROUNDS",
    "SANCTUM_STATEFUL_DOMAINS",
    "KEY_VALUE_STORE",
    "PREFIX_KEY",
    "LOG_LEVEL",
    "APP_KEY_CIPHER",
}

# Obvious dummy placeholder patterns in .env.example
DUMMY_PLACEHOLDER_REGEX = re.compile(
    r"^(your[-_]|<your|example|secret_here|token_here|change[-_]me|replace[-_]me|dummy|xxxx|null$)",
    re.IGNORECASE,
)

# Semantic Category Classifier
def classify_semantic_role(key: str) -> str:
    k = key.upper()
    if k.startswith("DB_") or "DATABASE" in k or "SQL" in k or "MONGO" in k:
        return "DATABASE"
    if any(s in k for s in ("AUTH", "SANCTUM", "JWT", "KEY", "TOKEN", "SECRET", "CIPHER", "BCRYPT")):
        return "AUTH_SECURITY"
    if any(s in k for s in ("MAIL_", "SMTP", "POSTMARK", "RESEND")):
        return "MAIL"
    if any(s in k for s in ("REDIS_", "CACHE_", "QUEUE_", "MEMCACHED")):
        return "CACHE_QUEUE"
    if any(s in k for s in ("AWS_", "S3_", "MINIO_", "BUCKET", "STORAGE_")):
        return "AWS_STORAGE"
    if any(s in k for s in ("BCA_", "PAYMENT_", "MIDTRANS_", "XENDIT_")):
        return "PAYMENT_GATEWAY"
    if any(s in k for s in ("LOG_", "TELESCOPE", "DEBUGBAR", "SENTRY")):
        return "LOGGING"
    if any(s in k for s in ("APP_", "VITE_", "MIX_", "SERVER_", "HOST", "PORT")):
        return "APPLICATION"
    return "GENERAL"


# ---------------------------------------------------------------------------
# Evidence Models
# ---------------------------------------------------------------------------

@dataclass
class EnvVariableEvidence:
    """
    Normalized metadata for a single environment variable declaration.
    CRITICAL: Never stores raw plaintext secret values.
    """
    key: str
    is_sensitive: bool
    sensitivity_tier: str  # SENSITIVE | NON_SENSITIVE | POTENTIALLY_SENSITIVE
    sensitivity_reason: str  # KEYWORD_MATCH | EXPLICIT_WHITELIST | FORMAT_PATTERN | ADVISORY_ENTROPY | NONE
    population_state: str  # EMPTY | PLACEHOLDER | POPULATED | INTERPOLATED
    is_empty: bool
    is_placeholder: bool
    is_interpolated: bool
    raw_length: int
    has_quotes: bool
    quote_type: str | None  # SINGLE | DOUBLE | None
    line_number: int
    source_file: str
    safe_value_preview: str | None  # None for sensitive variables; literal preview only for non-sensitive
    interpolated_variables: list[str] = field(default_factory=list)
    semantic_role: str = "GENERAL"


@dataclass
class EnvDriftFinding:
    """
    Evidence-backed drift finding for environment configuration contracts.
    """
    finding_id: str  # {workspace_id}:{repo_id}:{source_context}:{variable_key}:{classification_code}
    workspace_id: str
    repo_resource_id: str
    repo_canonical_name: str
    variable_key: str
    source_context: str  # ENV_SANDBOX | ENV_EXAMPLE | CENTRAL_TEMPLATE | HARNESS
    drift_dimension: str  # PRESENCE | POPULATION | VALUE | DOCUMENTATION | SYNTAX | SOURCE_INTEGRITY
    classification_code: str
    severity: str  # HIGH | MEDIUM | LOW | INFO
    confidence: str  # HIGH | MEDIUM | LOW
    message: str
    expected_state: dict[str, Any]
    observed_state: dict[str, Any]
    provenance: dict[str, Any]
    review_recommendation: str | None = None


@dataclass
class EnvSourceEvidence:
    """
    Metadata representation of a scanned configuration file.
    """
    file_type: str  # ENV_SANDBOX | ENV_EXAMPLE | CENTRAL_TEMPLATE | ACTIVE_LOCAL_ENV
    file_path: str
    exists: bool
    readability: str  # READABLE | UNREADABLE | NOT_FOUND
    variable_count: int
    sensitive_count: int
    duplicate_keys: list[str] = field(default_factory=list)
    parser_coverage: str = "FULL"  # FULL | PARTIAL_DYNAMIC_DEGRADED | UNSUPPORTED
    variables: dict[str, EnvVariableEvidence] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Sensitivity and Classification Heuristics
# ---------------------------------------------------------------------------

def classify_variable_sensitivity(key: str, raw_val: str) -> tuple[bool, str, str]:
    """
    Dual-stage secret classifier:
    1. Primary signal: Name-based pattern matching with explicit non-sensitive whitelist.
    2. Format signal: base64 prefixes or PEM headers.
    3. Advisory signal: High entropy (advisory only, does not force decision without ambiguity).
    Returns: (is_sensitive, sensitivity_tier, reason)
    """
    norm_key = key.strip().upper()

    # Stage 1A: Whitelist override (explicit non-sensitive)
    if norm_key in NON_SENSITIVE_WHITELIST:
        return (False, "NON_SENSITIVE", "EXPLICIT_WHITELIST")

    # Stage 1B: Known keyword match
    if _SENSITIVE_REGEX.search(norm_key):
        return (True, "SENSITIVE", "KEYWORD_MATCH")

    # Stage 2: Format inspection
    stripped_val = raw_val.strip()
    if stripped_val.startswith("base64:") and len(stripped_val) > 20:
        return (True, "SENSITIVE", "FORMAT_PATTERN_BASE64")
    if "-----BEGIN " in stripped_val:
        return (True, "SENSITIVE", "FORMAT_PATTERN_PEM")

    # Stage 3: Advisory entropy check (alphanumeric >= 32 chars without obvious separators)
    # Refinement B: Advisory only; marked POTENTIALLY_SENSITIVE without forcing raw masking if non-sensitive
    if len(stripped_val) >= 32 and re.match(r"^[A-Za-z0-9+/=_-]{32,}$", stripped_val):
        # Could be UUID, certificate hash, or long URL slug
        if not re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-", stripped_val.lower()):  # Exclude standard UUID
            return (False, "POTENTIALLY_SENSITIVE", "ADVISORY_ENTROPY")

    return (False, "NON_SENSITIVE", "NONE")


# ---------------------------------------------------------------------------
# Parser: Line-by-Line Dotenv Parsing
# ---------------------------------------------------------------------------

def parse_env_file(filepath: Path | str, file_type: str = "ENV_SANDBOX") -> EnvSourceEvidence:
    """
    Parse dotenv file with full syntax support:
    - Quoted / unquoted values
    - Empty values
    - Full-line comments and inline comments
    - Variable interpolation (${VAR})
    - Duplicate key detection
    - Zero plaintext secret persistence
    """
    p = Path(filepath)
    if not p.exists() or not p.is_file():
        return EnvSourceEvidence(
            file_type=file_type,
            file_path=str(p),
            exists=False,
            readability="NOT_FOUND",
            variable_count=0,
            sensitive_count=0,
            parser_coverage="UNSUPPORTED",
            variables={},
        )

    try:
        content = p.read_text(encoding="utf-8", errors="ignore")
    except Exception as e:
        return EnvSourceEvidence(
            file_type=file_type,
            file_path=str(p),
            exists=True,
            readability="UNREADABLE",
            variable_count=0,
            sensitive_count=0,
            parser_coverage="UNSUPPORTED",
            variables={},
        )

    lines = content.splitlines()
    variables: dict[str, EnvVariableEvidence] = {}
    seen_keys: list[str] = []
    duplicate_keys: list[str] = []
    sensitive_count = 0
    parser_degraded = False

    for line_num, line in enumerate(lines, 1):
        stripped = line.strip()
        # Skip blanks and full comments
        if not stripped or stripped.startswith("#"):
            continue

        # Strip export prefix if present
        if stripped.startswith("export "):
            stripped = stripped[7:].strip()

        # Assignment line check
        if "=" not in stripped:
            continue

        raw_key, _, raw_val = stripped.partition("=")
        key = raw_key.strip()
        val = raw_val.strip()

        if not key:
            continue

        # Duplicate tracking
        if key in seen_keys:
            if key not in duplicate_keys:
                duplicate_keys.append(key)
        else:
            seen_keys.append(key)

        # Quote handling
        has_quotes = False
        quote_type = None
        unquoted_val = val

        if (val.startswith('"') and val.endswith('"') and len(val) >= 2):
            has_quotes = True
            quote_type = "DOUBLE"
            unquoted_val = val[1:-1]
        elif (val.startswith("'") and val.endswith("'") and len(val) >= 2):
            has_quotes = True
            quote_type = "SINGLE"
            unquoted_val = val[1:-1]
        else:
            # Inline comment stripping for unquoted values
            if " #" in unquoted_val:
                unquoted_val = unquoted_val.split(" #")[0].strip()

        # Interpolation detection: ${VAR} or $VAR
        interpolated_vars = re.findall(r"\$\{([A-Za-z0-9_]+)\}", unquoted_val)
        is_interpolated = len(interpolated_vars) > 0

        # Population and placeholder evaluation
        raw_len = len(unquoted_val)
        is_empty = (raw_len == 0)
        is_placeholder = bool(DUMMY_PLACEHOLDER_REGEX.match(unquoted_val.lower()))

        if is_empty:
            population_state = "EMPTY"
        elif is_placeholder:
            population_state = "PLACEHOLDER"
        elif is_interpolated:
            population_state = "INTERPOLATED"
        else:
            population_state = "POPULATED"

        # Sensitivity classification
        is_sens, sens_tier, sens_reason = classify_variable_sensitivity(key, unquoted_val)
        if is_sens:
            sensitive_count += 1

        # Safe Value Preview: STRICTLY None or [REDACTED] for sensitive values!
        safe_preview = None
        if not is_sens and sens_tier != "POTENTIALLY_SENSITIVE":
            # Truncate benign preview to 80 chars
            safe_preview = unquoted_val[:80] if len(unquoted_val) <= 80 else unquoted_val[:77] + "..."
        else:
            safe_preview = "[REDACTED]"

        # Semantic Role
        role = classify_semantic_role(key)

        var_ev = EnvVariableEvidence(
            key=key,
            is_sensitive=is_sens,
            sensitivity_tier=sens_tier,
            sensitivity_reason=sens_reason,
            population_state=population_state,
            is_empty=is_empty,
            is_placeholder=is_placeholder,
            is_interpolated=is_interpolated,
            raw_length=raw_len,
            has_quotes=has_quotes,
            quote_type=quote_type,
            line_number=line_num,
            source_file=p.name,
            safe_value_preview=safe_preview,
            interpolated_variables=interpolated_vars,
            semantic_role=role,
        )

        # Store latest assignment (Laravel phpdotenv last-seen in file semantic)
        variables[key] = var_ev

    return EnvSourceEvidence(
        file_type=file_type,
        file_path=str(p),
        exists=True,
        readability="READABLE",
        variable_count=len(variables),
        sensitive_count=sensitive_count,
        duplicate_keys=duplicate_keys,
        parser_coverage="PARTIAL_DYNAMIC_DEGRADED" if parser_degraded else "FULL",
        variables=variables,
    )


# ---------------------------------------------------------------------------
# Comparator: Multidimensional Environment Contract Comparator
# ---------------------------------------------------------------------------

def compare_repository_env_contracts(
    workspace_id: str,
    repo_resource_id: str,
    repo_canonical_name: str,
    sandbox_ev: EnvSourceEvidence,
    example_ev: EnvSourceEvidence,
    template_ev: EnvSourceEvidence | None = None,
    local_ev: EnvSourceEvidence | None = None,
) -> dict[str, Any]:
    """
    Compare environment contracts for a single repository.
    Enforces H2.3-A approved decisions:
    - Asymmetric source handling (backend-it-daily, backend-logistic-daily)
    - Secret population state comparison (never plaintext equality)
    - Duplicate key detection
    - Central template divergence detection
    - Active local .env as secondary runtime observation
    """
    findings: list[EnvDriftFinding] = []
    aligned_variables: list[str] = []

    prefix = f"{workspace_id}:{repo_resource_id}"

    # 1. Asymmetry Case A: .env.sandbox is ABSENT (e.g. backend-it-daily)
    if not sandbox_ev.exists:
        # Emit a single source-level harness finding (H2.3-A Decision 2)
        findings.append(EnvDriftFinding(
            finding_id=f"{prefix}:HARNESS:ENV_SANDBOX:SOURCE_UNAVAILABLE",
            workspace_id=workspace_id,
            repo_resource_id=repo_resource_id,
            repo_canonical_name=repo_canonical_name,
            variable_key="ALL_VARIABLES",
            source_context="ENV_SANDBOX",
            drift_dimension="SOURCE_INTEGRITY",
            classification_code="SOURCE_UNAVAILABLE",
            severity="INFO",
            confidence="HIGH",
            message=f"Repository '{repo_canonical_name}' has no '.env.sandbox'; operates as an unprovisioned dependency in local sandbox.",
            expected_state={"sandbox_file_present": False, "harness_status": "UNPROVISIONED_SERVICE_DEPENDENCY"},
            observed_state={"sandbox_file_present": False},
            provenance={"repo": repo_canonical_name},
        ))

        # Check duplicate keys in example if present
        for dup in example_ev.duplicate_keys:
            findings.append(EnvDriftFinding(
                finding_id=f"{prefix}:ENV_EXAMPLE:{dup}:DUPLICATE_KEY_DECLARATION",
                workspace_id=workspace_id,
                repo_resource_id=repo_resource_id,
                repo_canonical_name=repo_canonical_name,
                variable_key=dup,
                source_context="ENV_EXAMPLE",
                drift_dimension="SYNTAX",
                classification_code="DUPLICATE_KEY_DECLARATION",
                severity="MEDIUM",
                confidence="HIGH",
                message=f"Variable '{dup}' is declared multiple times in .env.example.",
                expected_state={"duplicate": False},
                observed_state={"duplicate": True},
                provenance={"source_file": ".env.example"},
            ))

        evidence_hash = hashlib.sha256(json.dumps({
            "repo": repo_canonical_name,
            "status": "SOURCE_UNAVAILABLE",
            "findings_count": len(findings),
            "finding_ids": sorted([f.finding_id for f in findings]),
        }, sort_keys=True).encode("utf-8")).hexdigest()

        return {
            "repository_name": repo_canonical_name,
            "comparison_status": "SOURCE_UNAVAILABLE",
            "harness_status": "UNPROVISIONED_SERVICE_DEPENDENCY",
            "evidence_hash": evidence_hash,
            "aligned_variables_count": 0,
            "drift_findings_count": len(findings),
            "aligned_variables": [],
            "findings": [asdict(f) for f in findings],
        }

    # 2. Check duplicate key declarations in sandbox_ev
    for dup in sandbox_ev.duplicate_keys:
        findings.append(EnvDriftFinding(
            finding_id=f"{prefix}:ENV_SANDBOX:{dup}:DUPLICATE_KEY_DECLARATION",
            workspace_id=workspace_id,
            repo_resource_id=repo_resource_id,
            repo_canonical_name=repo_canonical_name,
            variable_key=dup,
            source_context="ENV_SANDBOX",
            drift_dimension="SYNTAX",
            classification_code="DUPLICATE_KEY_DECLARATION",
            severity="MEDIUM",
            confidence="HIGH",
            message=f"Variable '{dup}' is declared multiple times in .env.sandbox.",
            expected_state={"duplicate": False},
            observed_state={"duplicate": True},
            provenance={"source_file": ".env.sandbox"},
        ))

    # 3. Asymmetry Case B: .env.example is ABSENT (e.g. backend-logistic-daily)
    if not example_ev.exists:
        findings.append(EnvDriftFinding(
            finding_id=f"{prefix}:HARNESS:ENV_EXAMPLE:DOCUMENTATION_ABSENT",
            workspace_id=workspace_id,
            repo_resource_id=repo_resource_id,
            repo_canonical_name=repo_canonical_name,
            variable_key="ALL_VARIABLES",
            source_context="ENV_EXAMPLE",
            drift_dimension="DOCUMENTATION",
            classification_code="DOCUMENTATION_ABSENT",
            severity="MEDIUM",
            confidence="HIGH",
            message=f"Repository '{repo_canonical_name}' has no '.env.example' documentation.",
            expected_state={"example_file_present": True},
            observed_state={"example_file_present": False},
            provenance={"repo": repo_canonical_name},
        ))

    # 4. Core Comparison: .env.sandbox vs .env.example (When example_ev exists)
    s_vars = sandbox_ev.variables
    e_vars = example_ev.variables if example_ev.exists else {}

    if example_ev.exists:
        # Check variables expected by .env.example
        for k, e_var in e_vars.items():
            if k not in s_vars:
                # Missing from sandbox
                is_core = e_var.semantic_role in ("DATABASE", "AUTH_SECURITY", "APPLICATION")
                findings.append(EnvDriftFinding(
                    finding_id=f"{prefix}:ENV_SANDBOX:{k}:MISSING_FROM_SANDBOX",
                    workspace_id=workspace_id,
                    repo_resource_id=repo_resource_id,
                    repo_canonical_name=repo_canonical_name,
                    variable_key=k,
                    source_context="ENV_SANDBOX",
                    drift_dimension="PRESENCE",
                    classification_code="MISSING_FROM_SANDBOX",
                    severity="HIGH" if is_core else "MEDIUM",
                    confidence="HIGH",
                    message=f"Variable '{k}' declared in .env.example is missing from .env.sandbox.",
                    expected_state={"in_sandbox": True, "semantic_role": e_var.semantic_role},
                    observed_state={"in_sandbox": False},
                    provenance={"example_line": e_var.line_number, "role": e_var.semantic_role},
                ))
            else:
                s_var = s_vars[k]

                # Evaluate Sensitivity & Population State
                if s_var.is_sensitive:
                    # Sensitive variable comparison: population state ONLY!
                    if s_var.is_empty and not e_var.is_empty:
                        findings.append(EnvDriftFinding(
                            finding_id=f"{prefix}:ENV_SANDBOX:{k}:EMPTY_VALUE_IN_SANDBOX",
                            workspace_id=workspace_id,
                            repo_resource_id=repo_resource_id,
                            repo_canonical_name=repo_canonical_name,
                            variable_key=k,
                            source_context="ENV_SANDBOX",
                            drift_dimension="POPULATION",
                            classification_code="EMPTY_VALUE_IN_SANDBOX",
                            severity="HIGH" if e_var.semantic_role in ("DATABASE", "AUTH_SECURITY") else "MEDIUM",
                            confidence="HIGH",
                            message=f"Sensitive variable '{k}' is empty in .env.sandbox.",
                            expected_state={"population_state": "POPULATED"},
                            observed_state={"population_state": "EMPTY"},
                            provenance={"sandbox_line": s_var.line_number},
                        ))
                    elif s_var.is_placeholder:
                        findings.append(EnvDriftFinding(
                            finding_id=f"{prefix}:ENV_SANDBOX:{k}:PLACEHOLDER_UNRESOLVED",
                            workspace_id=workspace_id,
                            repo_resource_id=repo_resource_id,
                            repo_canonical_name=repo_canonical_name,
                            variable_key=k,
                            source_context="ENV_SANDBOX",
                            drift_dimension="POPULATION",
                            classification_code="PLACEHOLDER_UNRESOLVED",
                            severity="HIGH",
                            confidence="HIGH",
                            message=f"Sensitive variable '{k}' retains an unresolved dummy placeholder in .env.sandbox.",
                            expected_state={"is_placeholder": False},
                            observed_state={"is_placeholder": True},
                            provenance={"sandbox_line": s_var.line_number},
                        ))
                    else:
                        aligned_variables.append(k)
                else:
                    # Non-sensitive variable comparison
                    if s_var.is_empty and not e_var.is_empty:
                        findings.append(EnvDriftFinding(
                            finding_id=f"{prefix}:ENV_SANDBOX:{k}:EMPTY_VALUE_IN_SANDBOX",
                            workspace_id=workspace_id,
                            repo_resource_id=repo_resource_id,
                            repo_canonical_name=repo_canonical_name,
                            variable_key=k,
                            source_context="ENV_SANDBOX",
                            drift_dimension="POPULATION",
                            classification_code="EMPTY_VALUE_IN_SANDBOX",
                            severity="MEDIUM",
                            confidence="HIGH",
                            message=f"Variable '{k}' is empty in .env.sandbox but has default in .env.example.",
                            expected_state={"is_empty": False},
                            observed_state={"is_empty": True},
                            provenance={"sandbox_line": s_var.line_number},
                        ))
                    elif s_var.safe_value_preview != e_var.safe_value_preview:
                        # Value discrepancy on non-sensitive setting
                        if k in ("APP_ENV", "APP_DEBUG", "LOG_LEVEL"):
                            # Expected sandbox environment override
                            findings.append(EnvDriftFinding(
                                finding_id=f"{prefix}:ENV_SANDBOX:{k}:SANDBOX_OVERRIDE",
                                workspace_id=workspace_id,
                                repo_resource_id=repo_resource_id,
                                repo_canonical_name=repo_canonical_name,
                                variable_key=k,
                                source_context="ENV_SANDBOX",
                                drift_dimension="VALUE",
                                classification_code="SANDBOX_OVERRIDE",
                                severity="INFO",
                                confidence="HIGH",
                                message=f"Variable '{k}' is customized for sandbox environment ('{s_var.safe_value_preview}').",
                                expected_state={"example_value": e_var.safe_value_preview},
                                observed_state={"sandbox_value": s_var.safe_value_preview},
                                provenance={"sandbox_line": s_var.line_number},
                            ))
                            aligned_variables.append(k)
                        else:
                            findings.append(EnvDriftFinding(
                                finding_id=f"{prefix}:ENV_SANDBOX:{k}:VALUE_MISMATCH",
                                workspace_id=workspace_id,
                                repo_resource_id=repo_resource_id,
                                repo_canonical_name=repo_canonical_name,
                                variable_key=k,
                                source_context="ENV_SANDBOX",
                                drift_dimension="VALUE",
                                classification_code="VALUE_MISMATCH",
                                severity="MEDIUM",
                                confidence="HIGH",
                                message=f"Non-sensitive variable '{k}' differs between .env.example and .env.sandbox.",
                                expected_state={"example_value": e_var.safe_value_preview},
                                observed_state={"sandbox_value": s_var.safe_value_preview},
                                provenance={"sandbox_line": s_var.line_number},
                            ))
                    else:
                        aligned_variables.append(k)

        # Check variables in sandbox that are undocumented in example
        for k, s_var in s_vars.items():
            if k not in e_vars:
                findings.append(EnvDriftFinding(
                    finding_id=f"{prefix}:ENV_EXAMPLE:{k}:UNDOCUMENTED_IN_EXAMPLE",
                    workspace_id=workspace_id,
                    repo_resource_id=repo_resource_id,
                    repo_canonical_name=repo_canonical_name,
                    variable_key=k,
                    source_context="ENV_EXAMPLE",
                    drift_dimension="DOCUMENTATION",
                    classification_code="UNDOCUMENTED_IN_EXAMPLE",
                    severity="LOW" if not s_var.is_sensitive else "MEDIUM",
                    confidence="HIGH",
                    message=f"Variable '{k}' is present in .env.sandbox but undocumented in .env.example.",
                    expected_state={"documented_in_example": True},
                    observed_state={"documented_in_example": False},
                    provenance={"sandbox_line": s_var.line_number, "role": s_var.semantic_role},
                ))

    # 5. Central Sandbox Template Comparison (When template_ev exists)
    if template_ev and template_ev.exists:
        t_vars = template_ev.variables

        # Check keys in template missing in repo sandbox
        for tk, t_var in t_vars.items():
            if tk not in s_vars:
                findings.append(EnvDriftFinding(
                    finding_id=f"{prefix}:CENTRAL_TEMPLATE:{tk}:TEMPLATE_DIVERGENCE",
                    workspace_id=workspace_id,
                    repo_resource_id=repo_resource_id,
                    repo_canonical_name=repo_canonical_name,
                    variable_key=tk,
                    source_context="CENTRAL_TEMPLATE",
                    drift_dimension="PRESENCE",
                    classification_code="TEMPLATE_DIVERGENCE",
                    severity="MEDIUM",
                    confidence="HIGH",
                    message=f"Variable '{tk}' declared in central template is missing from repository .env.sandbox.",
                    expected_state={"in_repo_sandbox": True},
                    observed_state={"in_repo_sandbox": False},
                    provenance={"template_file": template_ev.file_path},
                ))

        # Check non-sensitive value differences against template
        for sk, s_var in s_vars.items():
            if sk in t_vars and not s_var.is_sensitive and not t_vars[sk].is_sensitive:
                if s_var.safe_value_preview != t_vars[sk].safe_value_preview:
                    findings.append(EnvDriftFinding(
                        finding_id=f"{prefix}:CENTRAL_TEMPLATE:{sk}:TEMPLATE_DIVERGENCE",
                        workspace_id=workspace_id,
                        repo_resource_id=repo_resource_id,
                        repo_canonical_name=repo_canonical_name,
                        variable_key=sk,
                        source_context="CENTRAL_TEMPLATE",
                        drift_dimension="VALUE",
                        classification_code="TEMPLATE_DIVERGENCE",
                        severity="LOW",
                        confidence="HIGH",
                        message=f"Non-sensitive variable '{sk}' diverges between central template and repository .env.sandbox.",
                        expected_state={"template_value": t_vars[sk].safe_value_preview},
                        observed_state={"sandbox_value": s_var.safe_value_preview},
                        provenance={"template_file": template_ev.file_path},
                    ))

    # Determine comparison status
    if not example_ev.exists:
        comp_status = "DOCUMENTATION_UNAVAILABLE"
    else:
        comp_status = "COMPARISON_COMPLETED"

    # Compute secret-safe deterministic evidence hash
    raw_hash_content = json.dumps({
        "repo": repo_canonical_name,
        "status": comp_status,
        "aligned_count": len(aligned_variables),
        "aligned_variables": sorted(aligned_variables),
        "findings_count": len(findings),
        "finding_ids": sorted([f.finding_id for f in findings]),
    }, sort_keys=True)
    evidence_hash = hashlib.sha256(raw_hash_content.encode("utf-8")).hexdigest()

    return {
        "repository_name": repo_canonical_name,
        "comparison_status": comp_status,
        "harness_status": "ACTIVE_HARNESS_PARTICIPANT",
        "evidence_hash": evidence_hash,
        "aligned_variables_count": len(aligned_variables),
        "drift_findings_count": len(findings),
        "aligned_variables": sorted(aligned_variables),
        "findings": [asdict(f) for f in findings],
    }


# ---------------------------------------------------------------------------
# Workspace Orchestration: Full Workspace Environment Contract Audit
# ---------------------------------------------------------------------------

def audit_workspace_env_contracts(
    db: Session,
    workspace_id: str,
    templates_dir: Path | str = DEFAULT_SANDBOX_TEMPLATES_DIR,
) -> dict[str, Any]:
    """
    Orchestrate full environment contract audit across all 9 active harness repositories in the workspace.
    Zero repository or configuration mutations.
    Zero plaintext secrets exposed.
    """
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        return {"error": f"Workspace {workspace_id} not found", "status": "WORKSPACE_NOT_FOUND"}

    # Query registered REPOSITORY resources in the workspace
    repo_resources = (
        db.query(Resource)
        .join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id)
        .filter(
            WorkspaceResource.workspace_id == workspace_id,
            Resource.resource_type == "REPOSITORY",
        )
        .all()
    )

    tpl_dir_path = Path(templates_dir)

    repo_reports: list[dict[str, Any]] = []
    total_findings = 0
    total_aligned = 0
    total_variables_analyzed = 0

    for r in sorted(repo_resources, key=lambda x: x.canonical_name):
        # Enforce Scope (Decision 1): strictly in ACTIVE_HARNESS_REPOSITORIES
        if r.canonical_name not in ACTIVE_HARNESS_REPOSITORIES:
            continue

        r_path = Path(r.physical_path) if r.physical_path else Path(f"C:/laragon/www/{r.canonical_name}")

        sandbox_file = r_path / ".env.sandbox"
        example_file = r_path / ".env.example"
        local_file = r_path / ".env"
        template_file = tpl_dir_path / f"{r.canonical_name}.env.sandbox"

        # Extract Evidence
        sandbox_ev = parse_env_file(sandbox_file, "ENV_SANDBOX")
        example_ev = parse_env_file(example_file, "ENV_EXAMPLE")
        template_ev = parse_env_file(template_file, "CENTRAL_TEMPLATE") if template_file.exists() else None
        local_ev = parse_env_file(local_file, "ACTIVE_LOCAL_ENV") if local_file.exists() else None

        total_variables_analyzed += sandbox_ev.variable_count + example_ev.variable_count

        # Run Comparison
        comparison = compare_repository_env_contracts(
            workspace_id=workspace_id,
            repo_resource_id=r.id,
            repo_canonical_name=r.canonical_name,
            sandbox_ev=sandbox_ev,
            example_ev=example_ev,
            template_ev=template_ev,
            local_ev=local_ev,
        )

        total_findings += comparison["drift_findings_count"]
        total_aligned += comparison["aligned_variables_count"]

        # Build repository report
        repo_reports.append({
            "repository_name": r.canonical_name,
            "repository_resource_id": r.id,
            "physical_path": str(r_path),
            "sources": {
                "sandbox_env": {
                    "exists": sandbox_ev.exists,
                    "variable_count": sandbox_ev.variable_count,
                    "sensitive_count": sandbox_ev.sensitive_count,
                    "readability": sandbox_ev.readability,
                },
                "example_env": {
                    "exists": example_ev.exists,
                    "variable_count": example_ev.variable_count,
                    "sensitive_count": example_ev.sensitive_count,
                    "readability": example_ev.readability,
                },
                "central_template": {
                    "exists": template_ev.exists if template_ev else False,
                    "variable_count": template_ev.variable_count if template_ev else 0,
                },
                "active_local_env": {
                    "exists": local_ev.exists if local_ev else False,
                    "variable_count": local_ev.variable_count if local_ev else 0,
                    "observation_role": "SECONDARY_RUNTIME_METADATA",
                },
            },
            "comparison": comparison,
        })

    # Overall Workspace Evidence Hash (Secret-safe, deterministic SHA-256)
    overall_hash = hashlib.sha256(
        json.dumps([r["comparison"]["evidence_hash"] for r in repo_reports], sort_keys=True).encode("utf-8")
    ).hexdigest()

    return {
        "workspace_id": workspace_id,
        "scanned_repositories_count": len(repo_reports),
        "total_variables_analyzed": total_variables_analyzed,
        "total_aligned_variables": total_aligned,
        "total_drift_findings": total_findings,
        "overall_evidence_hash": overall_hash,
        "audit_timestamp": datetime.now(timezone.utc).isoformat(),
        "repositories": repo_reports,
    }
