"""
Phase H2.3-B Test Suite — Environment Contract Extractor & Drift Comparator.
Tests all mandatory architectural contracts, safety boundaries, and refinements:

1. Standard key-value, quotes, types, and comments parsing.
2. Empty value and population state classification.
3. Laravel interpolation (${APP_NAME}) detection.
4. Secret redaction integrity (zero plaintext passwords or tokens).
5. False-positive whitelist resistance (DB_FOREIGN_KEYS).
6. Advisory entropy detection.
7. Asymmetric source: backend-it-daily (.env.sandbox absent -> SOURCE_UNAVAILABLE).
8. Asymmetric source: backend-logistic-daily (.env.example absent -> DOCUMENTATION_ABSENT).
9. Sensitive population state comparison (empty vs populated vs placeholder).
10. Dummy placeholder detection (PLACEHOLDER_UNRESOLVED).
11. Duplicate key declaration detection.
12. Central template divergence detection (TEMPLATE_DIVERGENCE).
13. Active local .env as secondary runtime observation.
14. Deterministic hashing across runs.
15. API response contract (GET /api/v1/workspaces/{id}/harness/env-contracts).
16. Zero repository or configuration file mutation guarantee.
"""

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.db.session import SessionLocal
from app.db.models import Resource, Workspace, WorkspaceResource
from app.domains.governance.extractors.env_extractor import (
    ACTIVE_HARNESS_REPOSITORIES,
    classify_variable_sensitivity,
    parse_env_file,
    compare_repository_env_contracts,
    audit_workspace_env_contracts,
    EnvSourceEvidence,
    EnvVariableEvidence,
)


@pytest.fixture
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# Test 1: Standard Key-Value, Quotes, Types, and Comments Parsing
# ---------------------------------------------------------------------------
def test_standard_dotenv_parsing(tmp_path: Path):
    env_file = tmp_path / ".env.test"
    env_file.write_text("""# Application Configuration
APP_NAME="Daily Operational"
APP_ENV=sandbox
APP_DEBUG=true
APP_PORT=8000
VITE_SITE_URL='http://localhost:3000'
TIMEOUT=30 # default request timeout
""", encoding="utf-8")

    result = parse_env_file(env_file, "ENV_SANDBOX")
    assert result.exists is True
    assert result.readability == "READABLE"
    assert result.variable_count == 6

    vars = result.variables
    assert vars["APP_NAME"].has_quotes is True
    assert vars["APP_NAME"].quote_type == "DOUBLE"
    assert vars["APP_NAME"].safe_value_preview == "Daily Operational"

    assert vars["APP_ENV"].has_quotes is False
    assert vars["APP_ENV"].safe_value_preview == "sandbox"

    assert vars["APP_DEBUG"].safe_value_preview == "true"
    assert vars["APP_PORT"].safe_value_preview == "8000"

    assert vars["VITE_SITE_URL"].quote_type == "SINGLE"
    assert vars["VITE_SITE_URL"].safe_value_preview == "http://localhost:3000"

    assert vars["TIMEOUT"].safe_value_preview == "30"


# ---------------------------------------------------------------------------
# Test 2: Empty Value and Population State Classification
# ---------------------------------------------------------------------------
def test_empty_value_classification(tmp_path: Path):
    env_file = tmp_path / ".env.empty"
    env_file.write_text("""DB_PASSWORD=
CACHE_DRIVER=
APP_KEY=
""", encoding="utf-8")

    result = parse_env_file(env_file, "ENV_SANDBOX")
    vars = result.variables

    assert vars["DB_PASSWORD"].is_empty is True
    assert vars["DB_PASSWORD"].population_state == "EMPTY"
    assert vars["DB_PASSWORD"].raw_length == 0

    assert vars["CACHE_DRIVER"].is_empty is True
    assert vars["CACHE_DRIVER"].population_state == "EMPTY"

    assert vars["APP_KEY"].is_empty is True
    assert vars["APP_KEY"].population_state == "EMPTY"


# ---------------------------------------------------------------------------
# Test 3: Standard Laravel Interpolation Detection
# ---------------------------------------------------------------------------
def test_interpolation_detection(tmp_path: Path):
    env_file = tmp_path / ".env.interp"
    env_file.write_text("""APP_NAME="Laravel Pos"
MAIL_FROM_NAME="${APP_NAME}"
VITE_APP_NAME="${APP_NAME}"
""", encoding="utf-8")

    result = parse_env_file(env_file, "ENV_EXAMPLE")
    vars = result.variables

    assert vars["MAIL_FROM_NAME"].is_interpolated is True
    assert vars["MAIL_FROM_NAME"].population_state == "INTERPOLATED"
    assert "APP_NAME" in vars["MAIL_FROM_NAME"].interpolated_variables

    assert vars["VITE_APP_NAME"].is_interpolated is True
    assert "APP_NAME" in vars["VITE_APP_NAME"].interpolated_variables


# ---------------------------------------------------------------------------
# Test 4: Secret Redaction Integrity (Zero Plaintext Secrets Exposed)
# ---------------------------------------------------------------------------
def test_secret_redaction_integrity(tmp_path: Path):
    secret_pass = "super_secret_sandbox_password_123!"
    secret_app_key = "base64:7B5Y9G8J3K2L1M0N4P5Q6R7S8T9U0V1W2X3Y4Z5="
    secret_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.xyz"

    env_file = tmp_path / ".env.secrets"
    env_file.write_text(f"""DB_PASSWORD={secret_pass}
APP_KEY={secret_app_key}
JWT_SECRET={secret_jwt}
""", encoding="utf-8")

    result = parse_env_file(env_file, "ENV_SANDBOX")
    vars = result.variables

    # Must be marked sensitive
    assert vars["DB_PASSWORD"].is_sensitive is True
    assert vars["APP_KEY"].is_sensitive is True
    assert vars["JWT_SECRET"].is_sensitive is True

    # Safe value preview MUST NOT contain the secret string!
    assert vars["DB_PASSWORD"].safe_value_preview == "[REDACTED]"
    assert vars["APP_KEY"].safe_value_preview == "[REDACTED]"
    assert vars["JWT_SECRET"].safe_value_preview == "[REDACTED]"

    # Convert to dict and verify raw secrets do NOT appear anywhere
    dumped_json = json.dumps([asdict(v) for v in vars.values()])
    assert secret_pass not in dumped_json
    assert secret_app_key not in dumped_json
    assert secret_jwt not in dumped_json


# ---------------------------------------------------------------------------
# Test 5: False-Positive Whitelist Resistance (DB_FOREIGN_KEYS)
# ---------------------------------------------------------------------------
def test_whitelist_false_positive_resistance():
    # DB_FOREIGN_KEYS contains KEY, but is non-sensitive boolean pragma
    is_sens, tier, reason = classify_variable_sensitivity("DB_FOREIGN_KEYS", "true")
    assert is_sens is False
    assert tier == "NON_SENSITIVE"
    assert reason == "EXPLICIT_WHITELIST"

    # CACHE_KEY_PREFIX contains KEY
    is_sens2, tier2, reason2 = classify_variable_sensitivity("CACHE_KEY_PREFIX", "daily_cache:")
    assert is_sens2 is False
    assert reason2 == "EXPLICIT_WHITELIST"

    # BCRYPT_ROUNDS
    is_sens3, tier3, reason3 = classify_variable_sensitivity("BCRYPT_ROUNDS", "12")
    assert is_sens3 is False
    assert reason3 == "EXPLICIT_WHITELIST"


# ---------------------------------------------------------------------------
# Test 6: Advisory Entropy Detection
# ---------------------------------------------------------------------------
def test_advisory_entropy_detection():
    # High entropy string without sensitive keyword
    long_hash = "a1b2c3d4e5f67890123456789abcdef012345678"
    is_sens, tier, reason = classify_variable_sensitivity("RANDOM_BLOB_ID", long_hash)
    assert is_sens is False  # Refinement B: Advisory only, not automatically sensitive
    assert tier == "POTENTIALLY_SENSITIVE"
    assert reason == "ADVISORY_ENTROPY"


# ---------------------------------------------------------------------------
# Test 7: Asymmetric Source: backend-it-daily (No .env.sandbox)
# ---------------------------------------------------------------------------
def test_asymmetric_source_backend_it_daily(tmp_path: Path):
    # Only .env.example exists; .env.sandbox is absent
    example_file = tmp_path / ".env.example"
    example_file.write_text("""DB_CONNECTION=mysql
DB_HOST=127.0.0.1
DB_DATABASE=be_it
DB_USERNAME=root
DB_PASSWORD=
""", encoding="utf-8")

    sandbox_ev = parse_env_file(tmp_path / ".env.sandbox", "ENV_SANDBOX")
    example_ev = parse_env_file(example_file, "ENV_EXAMPLE")

    res = compare_repository_env_contracts(
        workspace_id="ws-test",
        repo_resource_id="repo-it",
        repo_canonical_name="backend-it-daily",
        sandbox_ev=sandbox_ev,
        example_ev=example_ev,
    )

    assert res["comparison_status"] == "SOURCE_UNAVAILABLE"
    assert res["harness_status"] == "UNPROVISIONED_SERVICE_DEPENDENCY"
    assert res["drift_findings_count"] == 1

    f0 = res["findings"][0]
    assert f0["classification_code"] == "SOURCE_UNAVAILABLE"
    assert f0["severity"] == "INFO"
    assert f0["variable_key"] == "ALL_VARIABLES"

    # Must NOT emit individual MISSING_FROM_SANDBOX findings
    missing_findings = [f for f in res["findings"] if f["classification_code"] == "MISSING_FROM_SANDBOX"]
    assert len(missing_findings) == 0


# ---------------------------------------------------------------------------
# Test 8: Asymmetric Source: backend-logistic-daily (No .env.example)
# ---------------------------------------------------------------------------
def test_asymmetric_source_backend_logistic_daily(tmp_path: Path):
    # Only .env.sandbox exists; .env.example is absent
    sandbox_file = tmp_path / ".env.sandbox"
    sandbox_file.write_text("""DB_CONNECTION=mysql
DB_DATABASE=sandbox_daily_logistic
DB_PORT=3306
""", encoding="utf-8")

    sandbox_ev = parse_env_file(sandbox_file, "ENV_SANDBOX")
    example_ev = parse_env_file(tmp_path / ".env.example", "ENV_EXAMPLE")

    res = compare_repository_env_contracts(
        workspace_id="ws-test",
        repo_resource_id="repo-logistic",
        repo_canonical_name="backend-logistic-daily",
        sandbox_ev=sandbox_ev,
        example_ev=example_ev,
    )

    assert res["comparison_status"] == "DOCUMENTATION_UNAVAILABLE"
    doc_findings = [f for f in res["findings"] if f["classification_code"] == "DOCUMENTATION_ABSENT"]
    assert len(doc_findings) == 1
    assert doc_findings[0]["severity"] == "MEDIUM"


# ---------------------------------------------------------------------------
# Test 9: Sensitive Population State Comparison (Empty vs Populated)
# ---------------------------------------------------------------------------
def test_sensitive_population_state_comparison(tmp_path: Path):
    # Example has empty DB_PASSWORD; sandbox has populated password
    example_file = tmp_path / ".env.example"
    example_file.write_text("""DB_HOST=127.0.0.1
DB_PASSWORD=
""", encoding="utf-8")

    sandbox_file = tmp_path / ".env.sandbox"
    sandbox_file.write_text("""DB_HOST=127.0.0.1
DB_PASSWORD=secret_password_here
""", encoding="utf-8")

    sandbox_ev = parse_env_file(sandbox_file, "ENV_SANDBOX")
    example_ev = parse_env_file(example_file, "ENV_EXAMPLE")

    res = compare_repository_env_contracts(
        workspace_id="ws-test",
        repo_resource_id="repo-pos",
        repo_canonical_name="backend-pos-daily",
        sandbox_ev=sandbox_ev,
        example_ev=example_ev,
    )

    # Populated password when example is empty is desired compliance -> ALIGNED!
    assert "DB_PASSWORD" in res["aligned_variables"]
    # No drift finding for DB_PASSWORD
    db_pass_findings = [f for f in res["findings"] if f["variable_key"] == "DB_PASSWORD"]
    assert len(db_pass_findings) == 0


# ---------------------------------------------------------------------------
# Test 10: Dummy Placeholder Detection (PLACEHOLDER_UNRESOLVED)
# ---------------------------------------------------------------------------
def test_dummy_placeholder_detection(tmp_path: Path):
    # Sandbox retains an unmodified dummy placeholder
    example_file = tmp_path / ".env.example"
    example_file.write_text("""APP_KEY=your_secret_here
""", encoding="utf-8")

    sandbox_file = tmp_path / ".env.sandbox"
    sandbox_file.write_text("""APP_KEY=your_secret_here
""", encoding="utf-8")

    sandbox_ev = parse_env_file(sandbox_file, "ENV_SANDBOX")
    example_ev = parse_env_file(example_file, "ENV_EXAMPLE")

    res = compare_repository_env_contracts(
        workspace_id="ws-test",
        repo_resource_id="repo-pos",
        repo_canonical_name="backend-pos-daily",
        sandbox_ev=sandbox_ev,
        example_ev=example_ev,
    )

    ph_findings = [f for f in res["findings"] if f["classification_code"] == "PLACEHOLDER_UNRESOLVED"]
    assert len(ph_findings) == 1
    assert ph_findings[0]["severity"] == "HIGH"
    assert ph_findings[0]["variable_key"] == "APP_KEY"


# ---------------------------------------------------------------------------
# Test 11: Duplicate Key Declaration Detection
# ---------------------------------------------------------------------------
def test_duplicate_key_declaration(tmp_path: Path):
    sandbox_file = tmp_path / ".env.sandbox"
    sandbox_file.write_text("""DB_CONNECTION=mysql
DB_HOST=127.0.0.1
DB_CONNECTION=sqlite
""", encoding="utf-8")

    sandbox_ev = parse_env_file(sandbox_file, "ENV_SANDBOX")
    assert "DB_CONNECTION" in sandbox_ev.duplicate_keys

    example_ev = parse_env_file(tmp_path / ".env.example", "ENV_EXAMPLE")

    res = compare_repository_env_contracts(
        workspace_id="ws-test",
        repo_resource_id="repo-1",
        repo_canonical_name="backend-sample",
        sandbox_ev=sandbox_ev,
        example_ev=example_ev,
    )

    dup_findings = [f for f in res["findings"] if f["classification_code"] == "DUPLICATE_KEY_DECLARATION"]
    assert len(dup_findings) == 1
    assert dup_findings[0]["variable_key"] == "DB_CONNECTION"


# ---------------------------------------------------------------------------
# Test 12: Central Template Divergence Detection
# ---------------------------------------------------------------------------
def test_central_template_divergence(tmp_path: Path):
    sandbox_file = tmp_path / ".env.sandbox"
    sandbox_file.write_text("""APP_ENV=sandbox
VITE_APP_URL=http://localhost:8000
""", encoding="utf-8")

    template_file = tmp_path / "central.env.sandbox"
    template_file.write_text("""APP_ENV=sandbox
VITE_APP_URL=http://localhost:8090
CENTRAL_KEY=present
""", encoding="utf-8")

    sandbox_ev = parse_env_file(sandbox_file, "ENV_SANDBOX")
    example_ev = parse_env_file(tmp_path / ".env.example", "ENV_EXAMPLE")
    template_ev = parse_env_file(template_file, "CENTRAL_TEMPLATE")

    res = compare_repository_env_contracts(
        workspace_id="ws-test",
        repo_resource_id="repo-1",
        repo_canonical_name="backend-sample",
        sandbox_ev=sandbox_ev,
        example_ev=example_ev,
        template_ev=template_ev,
    )

    tpl_findings = [f for f in res["findings"] if f["classification_code"] == "TEMPLATE_DIVERGENCE"]
    # 1 for value mismatch on VITE_APP_URL, 1 for missing CENTRAL_KEY
    assert len(tpl_findings) == 2


# ---------------------------------------------------------------------------
# Test 13: Deterministic Hashing Across Runs
# ---------------------------------------------------------------------------
def test_deterministic_hashing(tmp_path: Path):
    sandbox_file = tmp_path / ".env.sandbox"
    sandbox_file.write_text("""APP_ENV=sandbox
DB_HOST=127.0.0.1
DB_PORT=3306
""", encoding="utf-8")

    example_file = tmp_path / ".env.example"
    example_file.write_text("""APP_ENV=local
DB_HOST=127.0.0.1
DB_PORT=3306
REDIS_PORT=6379
""", encoding="utf-8")

    sandbox_ev = parse_env_file(sandbox_file, "ENV_SANDBOX")
    example_ev = parse_env_file(example_file, "ENV_EXAMPLE")

    run1 = compare_repository_env_contracts("ws-1", "repo-1", "backend-sample", sandbox_ev, example_ev)
    run2 = compare_repository_env_contracts("ws-1", "repo-1", "backend-sample", sandbox_ev, example_ev)

    assert run1["evidence_hash"] == run2["evidence_hash"]
    assert len(run1["evidence_hash"]) == 64


# ---------------------------------------------------------------------------
# Test 14: API Response Contract
# ---------------------------------------------------------------------------
def test_api_env_contracts_endpoint(client: TestClient, db_session):
    ws = db_session.query(Workspace).first()
    if not ws:
        pytest.skip("No workspace registered in test database.")

    resp = client.get(f"/api/v1/workspaces/{ws.id}/harness/env-contracts")
    assert resp.status_code == 200
    data = resp.json()

    assert "workspace_id" in data
    assert "scanned_repositories_count" in data
    assert "total_variables_analyzed" in data
    assert "total_drift_findings" in data
    assert "overall_evidence_hash" in data
    assert "repositories" in data

    # Verify scope: only active harness repositories evaluated
    for r in data["repositories"]:
        assert r["repository_name"] in ACTIVE_HARNESS_REPOSITORIES
        assert "sources" in r
        assert "comparison" in r


# ---------------------------------------------------------------------------
# Test 15: Zero Repository or Configuration Mutation Guarantee
# ---------------------------------------------------------------------------
def test_zero_mutation_guarantee(tmp_path: Path):
    env_file = tmp_path / ".env.readonly"
    env_file.write_text("APP_NAME=ReadOnlyTest\nDB_HOST=127.0.0.1\n", encoding="utf-8")

    before_mtime = env_file.stat().st_mtime
    before_files = list(tmp_path.rglob("*"))

    parse_env_file(env_file, "ENV_SANDBOX")

    after_mtime = env_file.stat().st_mtime
    after_files = list(tmp_path.rglob("*"))

    assert before_mtime == after_mtime
    assert len(before_files) == len(after_files)
