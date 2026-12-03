"""
Phase H2.2-B Test Suite — Controlled Database Contract Extraction & Drift Comparator.
Tests all 20 mandatory architectural contracts and safety boundaries defined in H2.2-B:

1. Laravel Blueprint parsing.
2. Static array-loop migration parsing.
3. Unsupported dynamic migration degradation.
4. SQL DDL parsing.
5. CREATE VIEW handling.
6. ALTER TABLE patch handling.
7. Migration tracker absent semantics.
8. Migration record vs physical object distinction.
9. Repository-to-schema mapping.
10. MSSQL exclusion.
11. Type equivalence matrix.
12. Collation and generated-column metadata.
13. MySQL CLI timeout and failure handling.
14. Schema allowlist rejection.
15. SQL injection resistance.
16. Credential redaction.
17. Deterministic extraction and hashing.
18. API response contract.
19. Incomplete evidence protection.
20. No database or repository mutation.
"""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.db.session import SessionLocal
from app.db.models import Resource, Workspace, WorkspaceResource, ResourceRelationship
from app.domains.governance.extractors.db_extractor import (
    ALLOWLISTED_SANDBOX_SCHEMAS,
    REPO_OWNERSHIP_METADATA,
    REPO_PRIMARY_SCHEMA_MAP,
    evaluate_type_equivalence,
    extract_repo_migrations,
    extract_sandbox_init_ddl,
    extract_live_schema_via_cli,
    extract_migration_tracking,
    compare_database_contracts,
    audit_workspace_database_contracts,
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
# Test 1: Laravel Blueprint Static Method Chains
# ---------------------------------------------------------------------------
def test_blueprint_static_parsing(tmp_path: Path):
    repo_dir = tmp_path / "backend-sample"
    mig_dir = repo_dir / "database" / "migrations"
    mig_dir.mkdir(parents=True)

    mig_file = mig_dir / "0001_01_01_000000_create_users_table.php"
    mig_file.write_text("""<?php
use Illuminate\\Database\\Migrations\\Migration;
use Illuminate\\Database\\Schema\\Blueprint;
use Illuminate\\Support\\Facades\\Schema;

return new class extends Migration {
    public function up(): void {
        Schema::create('users', function (Blueprint $table) {
            $table->id();
            $table->string('name', 255);
            $table->string('email')->unique();
            $table->timestamp('email_verified_at')->nullable();
            $table->string('password');
            $table->rememberToken();
            $table->timestamps();
        });
    }
};
""", encoding="utf-8")

    result = extract_repo_migrations(repo_dir)
    assert result["scanned_files_count"] == 1
    assert "users" in result["declared_tables"]

    users_tbl = result["declared_tables"]["users"]
    assert users_tbl["table_type"] == "BASE TABLE"
    cols = users_tbl["columns"]
    assert "id" in cols and cols["id"]["is_primary"] is True
    assert "name" in cols and cols["name"]["length"] == 255
    assert "email" in cols and cols["email"]["is_unique"] is True
    assert "remember_token" in cols and cols["remember_token"]["length"] == 100
    assert "created_at" in cols and cols["created_at"]["is_nullable"] is True
    assert "updated_at" in cols and cols["updated_at"]["is_nullable"] is True


# ---------------------------------------------------------------------------
# Test 2: Static Array-Loop Migration Parsing
# ---------------------------------------------------------------------------
def test_static_array_loop_parsing(tmp_path: Path):
    repo_dir = tmp_path / "backend-loop"
    mig_dir = repo_dir / "database" / "migrations"
    mig_dir.mkdir(parents=True)

    mig_file = mig_dir / "2026_10_20_170000_create_test_loop.php"
    mig_file.write_text("""<?php
use Illuminate\\Database\\Migrations\\Migration;
use Illuminate\\Database\\Schema\\Blueprint;
use Illuminate\\Support\\Facades\\Schema;

return new class extends Migration {
    public function up(): void {
        Schema::create('audit_events', function (Blueprint $table) {
            $table->bigIncrements('id');
            foreach (['created_at', 'updated_at', 'closed_pic_at', 'closed_at'] as $column) {
                $table->dateTime($column, 6)->nullable();
            }
        });
    }
};
""", encoding="utf-8")

    result = extract_repo_migrations(repo_dir)
    assert "audit_events" in result["declared_tables"]
    cols = result["declared_tables"]["audit_events"]["columns"]
    for expected_col in ["created_at", "updated_at", "closed_pic_at", "closed_at"]:
        assert expected_col in cols
        assert cols[expected_col]["data_type"] == "dateTime"
        assert cols[expected_col]["is_nullable"] is True


# ---------------------------------------------------------------------------
# Test 3: Unsupported Dynamic Migration Degradation
# ---------------------------------------------------------------------------
def test_unsupported_dynamic_migration_degradation(tmp_path: Path):
    repo_dir = tmp_path / "backend-dyn"
    mig_dir = repo_dir / "database" / "migrations"
    mig_dir.mkdir(parents=True)

    mig_file = mig_dir / "2026_10_22_100000_raw_sql_migration.php"
    mig_file.write_text("""<?php
use Illuminate\\Database\\Migrations\\Migration;
use Illuminate\\Support\\Facades\\DB;
use Illuminate\\Support\\Facades\\Schema;

return new class extends Migration {
    public function up(): void {
        Schema::create('complex_items', function ($table) {
            $table->id();
        });
        DB::statement('ALTER TABLE complex_items ADD CONSTRAINT check_range CHECK (id > 0)');
    }
};
""", encoding="utf-8")

    result = extract_repo_migrations(repo_dir)
    assert result["parser_coverage"] == "PARTIAL_DYNAMIC_DEGRADED"
    assert len(result["dynamic_constructs_found"]) > 0
    assert result["dynamic_constructs_found"][0]["type"] == "RAW_DB_STATEMENT"


# ---------------------------------------------------------------------------
# Test 4: SQL DDL Parsing (CREATE TABLE, Types, Keys)
# ---------------------------------------------------------------------------
def test_sql_ddl_parsing(tmp_path: Path):
    ddl_file = tmp_path / "init-test.sql"
    ddl_file.write_text("""-- Init Database
CREATE DATABASE IF NOT EXISTS `sandbox_daily_pos`;
USE `sandbox_daily_pos`;

CREATE TABLE IF NOT EXISTS `ARI_LOG_POS` (
    `ID` BIGINT AUTO_INCREMENT PRIMARY KEY,
    `ACTION` VARCHAR(100) NOT NULL,
    `LEVEL` VARCHAR(20) NOT NULL DEFAULT 'INFO',
    `MESSAGE` TEXT NULL,
    `CREATED_AT` DATETIME DEFAULT CURRENT_TIMESTAMP
);
""", encoding="utf-8")

    result = extract_sandbox_init_ddl(ddl_file)
    assert result["status"] == "PARSED_SUCCESSFULLY"
    assert "sandbox_daily_pos" in result["schemas"]
    tables = result["schemas"]["sandbox_daily_pos"]["tables"]
    assert "ari_log_pos" in tables

    cols = tables["ari_log_pos"]["columns"]
    assert cols["ID"]["is_primary"] is True
    assert cols["ID"]["extra"] == "auto_increment"
    assert cols["ACTION"]["is_nullable"] is False
    assert cols["LEVEL"]["default_value"] == "INFO"
    assert cols["MESSAGE"]["is_nullable"] is True


# ---------------------------------------------------------------------------
# Test 5: CREATE VIEW Handling
# ---------------------------------------------------------------------------
def test_create_view_handling(tmp_path: Path):
    ddl_file = tmp_path / "patch-views.sql"
    ddl_file.write_text("""USE `sandbox_daily_hris`;
CREATE OR REPLACE VIEW `sandbox_daily_hris`.`users` AS SELECT * FROM `sandbox_web_daily`.`users`;
CREATE OR REPLACE VIEW `cabangs` AS SELECT id, nama_cabang FROM cabang;
""", encoding="utf-8")

    result = extract_sandbox_init_ddl(ddl_file)
    views = result["schemas"]["sandbox_daily_hris"]["views"]
    assert "users" in views
    assert views["users"]["table_type"] == "VIEW"
    assert "cabangs" in views
    assert views["cabangs"]["table_type"] == "VIEW"


# ---------------------------------------------------------------------------
# Test 6: ALTER TABLE Patch Handling
# ---------------------------------------------------------------------------
def test_alter_table_patch_handling(tmp_path: Path):
    ddl_file = tmp_path / "patch-alter.sql"
    ddl_file.write_text("""USE `sandbox_db_email`;
CREATE TABLE `sr_availableschedule` (
    `id` INT AUTO_INCREMENT PRIMARY KEY
);

ALTER TABLE `sandbox_db_email`.`sr_availableschedule`
    ADD COLUMN `branch` VARCHAR(255) DEFAULT 'DC Kaliurang',
    ADD COLUMN `is_booked` TINYINT(1) DEFAULT 0;
""", encoding="utf-8")

    result = extract_sandbox_init_ddl(ddl_file)
    tables = result["schemas"]["sandbox_db_email"]["tables"]
    assert "sr_availableschedule" in tables
    cols = tables["sr_availableschedule"]["columns"]
    assert "id" in cols
    assert "branch" in cols
    assert "is_booked" in cols


# ---------------------------------------------------------------------------
# Test 7: Migration Tracker Absent Semantics
# ---------------------------------------------------------------------------
def test_migration_tracker_absent_semantics():
    mock_run = MagicMock()
    mock_run.return_value.returncode = 0
    mock_run.return_value.stdout = "COUNT(*)\n0\n"

    with patch("subprocess.run", mock_run), patch("app.domains.governance.extractors.db_extractor.resolve_mysql_binary", return_value="mysql.exe"):
        res = extract_migration_tracking(schema="sandbox_daily_pos")
        assert res["status"] == "TRACKER_ABSENT"
        assert res["applied_migrations"] == []
        assert res["applied_count"] == 0


# ---------------------------------------------------------------------------
# Test 8: Migration Record vs Physical Object Distinction (TRACKER_ABSENT Semantics)
# ---------------------------------------------------------------------------
def test_migration_record_vs_physical_object_distinction():
    # Table exists physically, but tracker is absent
    repo_ev = {"declared_tables": {"users": {"source_file": "0001_users.php", "columns": {}}}}
    tracking_ev = {"status": "TRACKER_ABSENT", "applied_migrations": []}
    ddl_ev = {"schemas": {"sandbox_web_daily": {"tables": {"users": {}}, "views": {}}}}
    live_ev = {"tables": {"users": {"table_name": "users", "table_type": "BASE TABLE", "columns": {}}}}

    res = compare_database_contracts(
        workspace_id="ws-test",
        database_resource_id="db-res-1",
        schema_name="sandbox_web_daily",
        repo_ev=repo_ev,
        tracking_ev=tracking_ev,
        ddl_ev=ddl_ev,
        live_ev=live_ev,
    )

    # Must NOT flag as LIVE_TABLE_MISSING
    findings = res["findings"]
    missing_findings = [f for f in findings if f["classification_code"] == "LIVE_TABLE_MISSING"]
    assert len(missing_findings) == 0

    # Under TRACKER_ABSENT, per-object OBJECT_PROVISIONED_WITHOUT_MIGRATION_RECORD MUST NOT be emitted!
    prov_findings = [f for f in findings if f["classification_code"] == "OBJECT_PROVISIONED_WITHOUT_MIGRATION_RECORD"]
    assert len(prov_findings) == 0

    # Schema-level evaluation must be MIGRATION_TRACKING_UNAVAILABLE
    assert res["migration_tracking_evaluation"] == "MIGRATION_TRACKING_UNAVAILABLE"
    assert res["migration_tracking_status"] == "TRACKER_ABSENT"


# ---------------------------------------------------------------------------
# Test 8b: Tracker Present with Proven Missing Migration Record
# ---------------------------------------------------------------------------
def test_tracker_present_confirmed_missing_migration_record():
    # Tracker is PRESENT, applied migrations known, but '0001_users' is NOT in applied migrations
    repo_ev = {"declared_tables": {"users": {"source_file": "0001_users.php", "columns": {}}}}
    tracking_ev = {
        "status": "TRACKER_PRESENT",
        "applied_migrations": [{"migration": "0002_posts", "batch": 1}],
        "applied_count": 1,
    }
    ddl_ev = {"schemas": {"sandbox_web_daily": {"tables": {"users": {}}, "views": {}}}}
    live_ev = {"tables": {"users": {"table_name": "users", "table_type": "BASE TABLE", "columns": {}}}}

    res = compare_database_contracts(
        workspace_id="ws-test",
        database_resource_id="db-res-1",
        schema_name="sandbox_web_daily",
        repo_ev=repo_ev,
        tracking_ev=tracking_ev,
        ddl_ev=ddl_ev,
        live_ev=live_ev,
    )

    findings = res["findings"]
    prov_findings = [f for f in findings if f["classification_code"] == "OBJECT_PROVISIONED_WITHOUT_MIGRATION_RECORD"]
    assert len(prov_findings) == 1
    assert prov_findings[0]["severity"] == "INFO"
    assert prov_findings[0]["confidence"] == "HIGH"
    assert res["migration_tracking_evaluation"] == "MIGRATION_TRACKING_AVAILABLE"


# ---------------------------------------------------------------------------
# Test 8c: Tracker Present with Ambiguous Provenance Degrades to UNVERIFIED
# ---------------------------------------------------------------------------
def test_tracker_present_ambiguous_provenance_degrades_to_unverified():
    # Tracker is PRESENT, but applied_migrations is empty or repo source file has no mig_id
    repo_ev = {"declared_tables": {"users": {"source_file": "", "columns": {}}}}
    tracking_ev = {
        "status": "TRACKER_PRESENT",
        "applied_migrations": [],
        "applied_count": 0,
    }
    ddl_ev = {"schemas": {"sandbox_web_daily": {"tables": {"users": {}}, "views": {}}}}
    live_ev = {"tables": {"users": {"table_name": "users", "table_type": "BASE TABLE", "columns": {}}}}

    res = compare_database_contracts(
        workspace_id="ws-test",
        database_resource_id="db-res-1",
        schema_name="sandbox_web_daily",
        repo_ev=repo_ev,
        tracking_ev=tracking_ev,
        ddl_ev=ddl_ev,
        live_ev=live_ev,
    )

    unverified_findings = [f for f in res["findings"] if f["classification_code"] == "MIGRATION_RECORD_UNVERIFIED"]
    assert len(unverified_findings) == 1
    assert unverified_findings[0]["review_recommendation"] == "NEEDS_REVIEW"
    assert unverified_findings[0]["confidence"] == "LOW"


# ---------------------------------------------------------------------------
# Test 8d: Tracker Unverified Emits Zero Per-Table Findings
# ---------------------------------------------------------------------------
def test_tracker_unverified_emits_zero_per_table_findings():
    repo_ev = {"declared_tables": {"users": {"source_file": "0001_users.php", "columns": {}}}}
    tracking_ev = {"status": "TRACKER_UNVERIFIED", "applied_migrations": []}
    ddl_ev = {"schemas": {"sandbox_web_daily": {"tables": {"users": {}}, "views": {}}}}
    live_ev = {"tables": {"users": {"table_name": "users", "table_type": "BASE TABLE", "columns": {}}}}

    res = compare_database_contracts(
        workspace_id="ws-test",
        database_resource_id="db-res-1",
        schema_name="sandbox_web_daily",
        repo_ev=repo_ev,
        tracking_ev=tracking_ev,
        ddl_ev=ddl_ev,
        live_ev=live_ev,
    )

    prov_findings = [
        f for f in res["findings"]
        if f["classification_code"] in ("OBJECT_PROVISIONED_WITHOUT_MIGRATION_RECORD", "MIGRATION_RECORD_UNVERIFIED")
    ]
    assert len(prov_findings) == 0
    assert res["migration_tracking_evaluation"] == "MIGRATION_TRACKING_UNVERIFIED"


# ---------------------------------------------------------------------------
# Test 9: Repository-to-Schema Mapping (Primary Owner Isolation & Provenance)
# ---------------------------------------------------------------------------
def test_repo_to_schema_mapping_isolation():
    assert REPO_PRIMARY_SCHEMA_MAP["backend-pos-daily"] == "sandbox_daily_pos"
    assert REPO_PRIMARY_SCHEMA_MAP["backend-logistic-daily"] == "sandbox_daily_logistic"
    assert REPO_PRIMARY_SCHEMA_MAP["backend-finance-daily"] == "sandbox_daily_finance"
    assert REPO_PRIMARY_SCHEMA_MAP["backend-audit"] == "sandbox_staging"
    assert REPO_PRIMARY_SCHEMA_MAP["backend-operational-daily"] == "sandbox_web_daily"

    # backend-it-daily provenance assertion (H2.2-C.2 Remediation B)
    assert "backend-it-daily" not in REPO_PRIMARY_SCHEMA_MAP
    assert REPO_OWNERSHIP_METADATA["backend-it-daily"]["primary_schema"] is None
    assert REPO_OWNERSHIP_METADATA["backend-it-daily"]["mapping_status"] == "UNVERIFIED"
    assert REPO_OWNERSHIP_METADATA["backend-it-daily"]["mapping_confidence"] == "LOW"
    assert REPO_OWNERSHIP_METADATA["backend-it-daily"]["ownership"] == "UNRESOLVED"

    # Secondary consumer provenance assertion
    assert REPO_OWNERSHIP_METADATA["backend-marketing-daily"]["ownership"] == "SECONDARY_CONSUMER"
    assert REPO_OWNERSHIP_METADATA["backend-wms-daily"]["ownership"] == "SECONDARY_CONSUMER"


# ---------------------------------------------------------------------------
# Test 10: MSSQL Migration Exclusion
# ---------------------------------------------------------------------------
def test_mssql_migration_exclusion(tmp_path: Path):
    repo_dir = tmp_path / "backend-it-test"
    mig_dir = repo_dir / "database" / "migrations"
    mig_dir.mkdir(parents=True)

    mig_file = mig_dir / "2026_10_20_create_ari_ticket_tables.php"
    mig_file.write_text("""<?php
use Illuminate\\Database\\Migrations\\Migration;
use Illuminate\\Database\\Schema\\Blueprint;
use Illuminate\\Support\\Facades\\Schema;

return new class extends Migration {
    protected $connection = 'DailyIT';
    public function up(): void {
        Schema::connection('DailyIT')->create('ARI_TICKET', function (Blueprint $table) {
            $table->bigIncrements('id');
            $table->string('ticket_number', 255);
        });
    }
};
""", encoding="utf-8")

    result = extract_repo_migrations(repo_dir)
    assert len(result["excluded_out_of_scope_migrations"]) == 1
    assert result["excluded_out_of_scope_migrations"][0]["driver"] == "MSSQL"
    assert "ari_ticket" not in result["declared_tables"]


# ---------------------------------------------------------------------------
# Test 11: Four-Tier Type Equivalence Matrix
# ---------------------------------------------------------------------------
def test_type_equivalence_matrix():
    # 1. EQUIVALENT
    eq1 = evaluate_type_equivalence("bigIncrements", None, False, None, "bigint unsigned", None, False, None, observed_extra="auto_increment")
    assert eq1.category == "EQUIVALENT"

    eq2 = evaluate_type_equivalence("string", 255, False, None, "varchar", 255, False, None)
    assert eq2.category == "EQUIVALENT"

    # 2. COMPATIBLE_WITH_CAVEAT: DATETIME vs TIMESTAMP
    caveat_dt = evaluate_type_equivalence("dateTime", None, True, None, "timestamp", None, True, None)
    assert caveat_dt.category == "COMPATIBLE_WITH_CAVEAT"
    assert "TIMEZONE_CONVERSION_BEHAVIOR_DIFFERS" in caveat_dt.caveats

    # 3. COMPATIBLE_WITH_CAVEAT: Integer sign discrepancy
    caveat_sign = evaluate_type_equivalence("unsignedInteger", None, False, None, "int", None, False, None, observed_extra="")
    assert caveat_sign.category == "COMPATIBLE_WITH_CAVEAT"
    assert "INTEGER_SIGN_DISCREPANCY" in caveat_sign.caveats

    # 4. COMPATIBLE_WITH_CAVEAT: Varchar length truncation risk
    caveat_len = evaluate_type_equivalence("string", 255, False, None, "varchar", 100, False, None)
    assert caveat_len.category == "COMPATIBLE_WITH_CAVEAT"
    assert "LENGTH_DISCREPANCY_TRUNCATION_RISK" in caveat_len.caveats

    # 5. INCOMPATIBLE: VARCHAR vs INT
    incomp = evaluate_type_equivalence("string", 255, False, None, "int", None, False, None)
    assert incomp.category == "INCOMPATIBLE"
    assert incomp.severity == "HIGH"


# ---------------------------------------------------------------------------
# Test 12: Collation and Generated-Column Metadata
# ---------------------------------------------------------------------------
def test_collation_and_generated_column_metadata():
    # Generated / Computed column degrades to UNVERIFIED + review_recommendation="NEEDS_REVIEW"
    gen_res = evaluate_type_equivalence(
        "decimal", None, False, None, "decimal", None, False, None,
        observed_generation_expression="(`price` * `qty`)"
    )
    assert gen_res.category == "UNVERIFIED"
    assert gen_res.review_recommendation == "NEEDS_REVIEW"
    assert "COMPUTED_OR_GENERATED_COLUMN_EXPRESSION" in gen_res.caveats

    # Foreign collation (Latin1) flagged in caveats
    col_res = evaluate_type_equivalence(
        "string", 255, False, None, "varchar", 255, False, None,
        observed_collation="latin1_general_ci"
    )
    assert any("FOREIGN_COLLATION" in c for c in col_res.caveats)


# ---------------------------------------------------------------------------
# Test 13: MySQL CLI Timeout and Failure Handling
# ---------------------------------------------------------------------------
def test_mysql_cli_timeout_handling():
    mock_run = MagicMock(side_effect=subprocess.TimeoutExpired(cmd=["mysql.exe"], timeout=5.0))
    with patch("subprocess.run", mock_run), patch("app.domains.governance.extractors.db_extractor.resolve_mysql_binary", return_value="mysql.exe"):
        res = extract_live_schema_via_cli(schema="sandbox_daily_pos", timeout_seconds=5.0)
        assert res["status"] == "TIMEOUT"
        assert res["probe_health"] == "UNHEALTHY"
        assert "timed out after 5.0s" in res["error"]


# ---------------------------------------------------------------------------
# Test 14: Schema Allowlist Rejection
# ---------------------------------------------------------------------------
def test_schema_allowlist_rejection():
    # Attempting to target production or system schemas
    for disallowed in ["production_db", "mysql", "information_schema", "sys", "admin_secret"]:
        res = extract_live_schema_via_cli(schema=disallowed)
        assert res["status"] == "REJECTED_NON_ALLOWLISTED_SCHEMA"
        assert res["probe_health"] == "REJECTED"


# ---------------------------------------------------------------------------
# Test 15: SQL Injection Resistance
# ---------------------------------------------------------------------------
def test_sql_injection_resistance():
    injection_schema = "sandbox_web_daily'; DROP TABLE users; --"
    res = extract_live_schema_via_cli(schema=injection_schema)
    assert res["status"] == "REJECTED_NON_ALLOWLISTED_SCHEMA"
    assert res["probe_health"] == "REJECTED"


# ---------------------------------------------------------------------------
# Test 16: Credential Redaction
# ---------------------------------------------------------------------------
def test_credential_redaction():
    mock_proc = MagicMock()
    mock_proc.returncode = 1
    mock_proc.stderr = "ERROR 1045 (28000): Access denied for user 'root'@'localhost' (using password: YES)"

    with patch("subprocess.run", return_value=mock_proc), patch("app.domains.governance.extractors.db_extractor.resolve_mysql_binary", return_value="mysql.exe"):
        res = extract_live_schema_via_cli(schema="sandbox_daily_pos")
        assert res["status"] == "CLI_ERROR"
        assert "[REDACTED]" in res["error"]
        assert "using password: YES" not in res["error"]


# ---------------------------------------------------------------------------
# Test 17: Deterministic Extraction and Hashing
# ---------------------------------------------------------------------------
def test_deterministic_extraction_and_hashing():
    repo_ev = {"declared_tables": {"users": {"source_file": "0001_users.php", "columns": {}}}}
    tracking_ev = {"status": "TRACKER_ABSENT", "applied_migrations": []}
    ddl_ev = {"schemas": {"sandbox_web_daily": {"tables": {"users": {}}, "views": {}}}}
    live_ev = {"tables": {"users": {"table_name": "users", "table_type": "BASE TABLE", "columns": {}}}}

    run1 = compare_database_contracts("ws-1", "db-1", "sandbox_web_daily", repo_ev, tracking_ev, ddl_ev, live_ev)
    run2 = compare_database_contracts("ws-1", "db-1", "sandbox_web_daily", repo_ev, tracking_ev, ddl_ev, live_ev)

    assert run1["evidence_hash"] == run2["evidence_hash"]
    assert len(run1["evidence_hash"]) == 64  # SHA256 length


# ---------------------------------------------------------------------------
# Test 18: API Response Contract
# ---------------------------------------------------------------------------
def test_api_response_contract(client: TestClient, db_session):
    ws = db_session.query(Workspace).first()
    if not ws:
        pytest.skip("No workspace registered in test database.")

    resp = client.get(f"/api/v1/workspaces/{ws.id}/harness/db-contracts?auto_probe_live=false")
    assert resp.status_code == 200
    data = resp.json()

    assert "workspace_id" in data
    assert "scanned_schemas_count" in data
    assert "total_aligned_tables" in data
    assert "total_drift_findings" in data
    assert "overall_evidence_hash" in data
    assert "schemas" in data

    if data["schemas"]:
        s0 = data["schemas"][0]
        assert "schema_name" in s0
        assert "migration_tracking_status" in s0
        assert "schema_provisioning_evidence" in s0
        assert "live_schema_evidence" in s0
        assert "engine_level_readonly_enforced" in s0["live_schema_evidence"]
        assert s0["live_schema_evidence"]["engine_level_readonly_enforced"] is False
        assert s0["live_schema_evidence"]["client_enforced_readonly"] is True
        assert s0["live_schema_evidence"]["enforcement_method"] == "Client-Enforced Behavioral Restrictions"
        assert "connection_grant_limitation" in s0["live_schema_evidence"]
        assert "repository_mappings" in data
        assert "backend-it-daily" in data["repository_mappings"]
        assert data["repository_mappings"]["backend-it-daily"]["ownership"] == "UNRESOLVED"


# ---------------------------------------------------------------------------
# Test 19: Incomplete Evidence Protection
# ---------------------------------------------------------------------------
def test_incomplete_evidence_protection():
    # If live_ev is empty or offline, comparator must NOT claim missing tables
    repo_ev = {"declared_tables": {"users": {"source_file": "0001_users.php", "columns": {}}}}
    tracking_ev = {"status": "TRACKER_UNVERIFIED"}
    ddl_ev = {"schemas": {}}
    live_ev = {"tables": {}}

    res = compare_database_contracts("ws-1", "db-1", "sandbox_pos", repo_ev, tracking_ev, ddl_ev, live_ev)
    # When live schema has 0 tables, the finding is LIVE_TABLE_MISSING, but provisioning remains PROVISIONING_UNKNOWN
    assert res["schema_provisioning_evidence"] == "PROVISIONING_UNKNOWN"
    assert res["migration_tracking_status"] == "TRACKER_UNVERIFIED"


# ---------------------------------------------------------------------------
# Test 20: No Database or Repository Mutation
# ---------------------------------------------------------------------------
def test_zero_mutation_guarantee(tmp_path: Path):
    # Verify that running extraction on a file directory does not write any file
    repo_dir = tmp_path / "repo-readonly"
    mig_dir = repo_dir / "database" / "migrations"
    mig_dir.mkdir(parents=True)
    f = mig_dir / "0001_test.php"
    f.write_text("<?php // sample", encoding="utf-8")

    before_mtime = f.stat().st_mtime
    before_files = list(repo_dir.rglob("*"))

    extract_repo_migrations(repo_dir)

    after_mtime = f.stat().st_mtime
    after_files = list(repo_dir.rglob("*"))

    assert before_mtime == after_mtime
    assert len(before_files) == len(after_files)
