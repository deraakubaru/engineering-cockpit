"""
Domain G — Phase H2.2-B: Database Contract Extraction & Drift Comparator.
Aligned with ADR-059, ADR-060, H2.0, H2.2-A, and H2.2-A.1.

Key Architectural Guarantees Enforced:
1. Orthogonal Tracking vs Provisioning: Decouples migration_tracking_status (TRACKER_PRESENT | TRACKER_ABSENT | TRACKER_UNVERIFIED)
   from schema_provisioning_evidence (STATIC_DDL_AVAILABLE | STATIC_DDL_MATCHED | STATIC_DDL_PARTIALLY_MATCHED | PROVISIONING_UNKNOWN).
   Never infers migration failure or manual DDL solely from an absent migration tracker.
2. Read-Only Safety Boundary: Explicitly reports that engine-level read-only privilege enforcement is unavailable (root account has
   write grants on MySQL), and enforces read-only access strictly via client-side statement allowlisting (SELECT on information_schema),
   subprocess argument sandboxing (shell=False), hard timeouts (5000ms), and credential redaction.
3. Explicit Repository-to-Schema Mapping: Binds migrations strictly to the Primary Schema Owner. Referenced secondary database
   dependencies are recognized as dependencies, not schema ownership.
4. MSSQL Driver Exclusion: Migrations targeting DailyIT / sqlsrv are classified as OUT_OF_SCOPE_DRIVER and excluded from MySQL comparisons.
5. Four-Tier Type Equivalence Matrix: EQUIVALENT | COMPATIBLE_WITH_CAVEAT | INCOMPATIBLE | UNVERIFIED.
   Preserves caveats for DATETIME vs TIMESTAMP, signedness, varchar length variances, nullability relaxation, and collation.
6. Non-Presumptive Rule: Unresolved dynamic syntax (loops over variables, raw DB::statements) degrades to UNVERIFIED with
   review_recommendation="NEEDS_REVIEW". Never infers missing tables from parser limitations.
7. Zero-Dependency Introspection: Introspects MySQL via managed toolchain CLI with -B (TSV output) parsed with Python csv.DictReader.
   Zero third-party driver dependencies required.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any
from sqlalchemy.orm import Session

from app.db.models import (
    Resource,
    Workspace,
    WorkspaceResource,
    ResourceRelationship,
)

# Canonical allowlisted sandbox database schemas (ADR-015, H2.0, H2.2-A)
ALLOWLISTED_SANDBOX_SCHEMAS: set[str] = {
    "sandbox_web_daily",
    "sandbox_daily_finance",
    "sandbox_daily_hris",
    "sandbox_staging",
    "sandbox_daily_pos",
    "sandbox_daily_logistic",
    "sandbox_db_email",
}

# Repository Primary Schema Ownership with provenance metadata (H2.2-C.2 Section 3)
REPO_OWNERSHIP_METADATA: dict[str, dict[str, Any]] = {
    "backend-pos-daily": {
        "primary_schema": "sandbox_daily_pos",
        "mapping_status": "EXPLICIT_CONFIG",
        "mapping_confidence": "HIGH",
        "ownership": "PRIMARY_OWNER",
        "evidence_source": "backend-pos-daily/.env.sandbox: DB_DATABASE=sandbox_daily_pos",
    },
    "backend-logistic-daily": {
        "primary_schema": "sandbox_daily_logistic",
        "mapping_status": "EXPLICIT_CONFIG",
        "mapping_confidence": "HIGH",
        "ownership": "PRIMARY_OWNER",
        "evidence_source": "backend-logistic-daily/.env.sandbox: DB_DATABASE=sandbox_daily_logistic",
    },
    "backend-finance-daily": {
        "primary_schema": "sandbox_daily_finance",
        "mapping_status": "EXPLICIT_CONFIG",
        "mapping_confidence": "HIGH",
        "ownership": "PRIMARY_OWNER",
        "evidence_source": "backend-finance-daily/.env.sandbox: DB_DATABASE=sandbox_daily_finance",
    },
    "backend-operational-daily": {
        "primary_schema": "sandbox_web_daily",
        "mapping_status": "EXPLICIT_CONFIG",
        "mapping_confidence": "HIGH",
        "ownership": "PRIMARY_OWNER",
        "evidence_source": "backend-operational-daily/.env.sandbox: DB_DATABASE=sandbox_web_daily",
    },
    "backend-marketing-daily": {
        "primary_schema": "sandbox_web_daily",
        "mapping_status": "SHARED_CONSUMER",
        "mapping_confidence": "MEDIUM",
        "ownership": "SECONDARY_CONSUMER",
        "evidence_source": "backend-marketing-daily/.env.sandbox: DB_DATABASE=sandbox_web_daily (Shared Auth/Core)",
    },
    "backend-wms-daily": {
        "primary_schema": "sandbox_web_daily",
        "mapping_status": "SHARED_CONSUMER",
        "mapping_confidence": "MEDIUM",
        "ownership": "SECONDARY_CONSUMER",
        "evidence_source": "backend-wms-daily/.env.sandbox: DB_DATABASE=sandbox_web_daily (Shared Auth/Core)",
    },
    "backend-it-daily": {
        "primary_schema": None,
        "mapping_status": "UNVERIFIED",
        "mapping_confidence": "LOW",
        "ownership": "UNRESOLVED",
        "evidence_source": "backend-it-daily/.env.example: DB_DATABASE=be_it (unprovisioned); DailyIT is MSSQL",
    },
    "backend-audit": {
        "primary_schema": "sandbox_staging",
        "mapping_status": "EXPLICIT_CONFIG",
        "mapping_confidence": "HIGH",
        "ownership": "PRIMARY_OWNER",
        "evidence_source": "backend-audit/.env.sandbox: DB_DATABASE=sandbox_staging",
    },
}

# Derived strict primary ownership map (only unambiguous primary owners)
REPO_PRIMARY_SCHEMA_MAP: dict[str, str] = {
    repo: meta["primary_schema"]
    for repo, meta in REPO_OWNERSHIP_METADATA.items()
    if meta["primary_schema"] is not None and meta["ownership"] == "PRIMARY_OWNER"
}

# Known Laragon toolchain path for MySQL 8.4 CLI
DEFAULT_LARAGON_MYSQL_BIN = "C:/laragon/bin/mysql/mysql-8.4.3-winx64/bin/mysql.exe"


def resolve_mysql_binary(custom_path: str | None = None) -> str | None:
    """Resolve MySQL CLI client path from custom input, Laragon toolchain, or system PATH."""
    if custom_path and Path(custom_path).is_file():
        return str(Path(custom_path).resolve())
    if Path(DEFAULT_LARAGON_MYSQL_BIN).is_file():
        return str(Path(DEFAULT_LARAGON_MYSQL_BIN).resolve())
    sys_which = shutil.which("mysql")
    if sys_which:
        return str(Path(sys_which).resolve())
    return None


@dataclass
class ColumnEvidence:
    name: str
    data_type: str
    length: int | None = None
    precision: int | None = None
    scale: int | None = None
    is_nullable: bool = True
    is_primary: bool = False
    is_unique: bool = False
    default_value: Any = None
    extra: str = ""
    collation: str | None = None
    generation_expression: str | None = None
    source_provenance: str = ""


@dataclass
class TableEvidence:
    table_name: str
    table_type: str = "BASE TABLE"  # "BASE TABLE" | "VIEW"
    columns: dict[str, ColumnEvidence] = field(default_factory=dict)
    primary_keys: list[str] = field(default_factory=list)
    indexes: list[dict[str, Any]] = field(default_factory=list)
    foreign_keys: list[dict[str, Any]] = field(default_factory=list)
    source_file: str = ""
    connection_declared: str = "mysql"
    driver: str = "mysql"
    is_unverified: bool = False
    review_recommendation: str | None = None
    dynamic_constructs: list[str] = field(default_factory=list)


@dataclass
class TypeEquivalenceResult:
    category: str  # EQUIVALENT | COMPATIBLE_WITH_CAVEAT | INCOMPATIBLE | UNVERIFIED
    caveats: list[str] = field(default_factory=list)
    confidence: str = "HIGH"  # HIGH | MEDIUM | LOW
    severity: str = "INFO"  # HIGH | MEDIUM | LOW | INFO (never NEEDS_REVIEW as severity)
    review_recommendation: str | None = None  # e.g. "NEEDS_REVIEW"
    mismatch_direction: str = "MATCHED"


@dataclass
class DatabaseDriftFinding:
    finding_id: str
    workspace_id: str
    database_resource_id: str
    schema_name: str
    object_type: str  # "TABLE" | "COLUMN" | "VIEW"
    object_name: str
    drift_dimension: str  # "PRESENCE" | "TYPE" | "NULLABILITY" | "DEFAULT" | "MIGRATION_RECORD"
    classification_code: str
    severity: str  # "HIGH" | "MEDIUM" | "LOW" | "INFO"
    confidence: str  # "HIGH" | "MEDIUM" | "LOW"
    review_recommendation: str | None = None
    message: str = ""
    expected_definition: dict[str, Any] = field(default_factory=dict)
    observed_definition: dict[str, Any] = field(default_factory=dict)
    provenance: dict[str, Any] = field(default_factory=dict)


def evaluate_type_equivalence(
    expected_type: str,
    expected_length: int | None,
    expected_nullable: bool,
    expected_default: Any,
    observed_type: str,
    observed_length: int | None,
    observed_nullable: bool,
    observed_default: Any,
    observed_extra: str = "",
    observed_collation: str | None = None,
    observed_generation_expression: str | None = None,
) -> TypeEquivalenceResult:
    """
    Evaluate structural equivalence between expected (migration/DDL) and observed (live) column.
    Enforces H2.2-A.1 Section 5 four-tier type equivalence matrix.
    """
    exp_t = (expected_type or "").strip().lower()
    obs_t = (observed_type or "").strip().lower()

    caveats: list[str] = []

    # 1. Unverified dynamic or generated columns
    if observed_generation_expression:
        return TypeEquivalenceResult(
            category="UNVERIFIED",
            caveats=["COMPUTED_OR_GENERATED_COLUMN_EXPRESSION"],
            confidence="MEDIUM",
            severity="INFO",
            review_recommendation="NEEDS_REVIEW",
            mismatch_direction=f"{exp_t} vs GENERATED({observed_generation_expression})",
        )

    # 2. Base type mapping
    type_alias_map = {
        "bigincrements": ("bigint", True, True),  # (canonical_type, is_unsigned, is_auto_inc)
        "increments": ("int", True, True),
        "id": ("bigint", True, True),
        "unsignedbiginteger": ("bigint", True, False),
        "unsignedinteger": ("int", True, False),
        "unsignedtinyinteger": ("tinyint", True, False),
        "biginteger": ("bigint", False, False),
        "integer": ("int", False, False),
        "tinyinteger": ("tinyint", False, False),
        "smallinteger": ("smallint", False, False),
        "boolean": ("tinyint", False, False),
        "bool": ("tinyint", False, False),
        "string": ("varchar", False, False),
        "datetime": ("datetime", False, False),
        "timestamp": ("timestamp", False, False),
        "text": ("text", False, False),
        "longtext": ("longtext", False, False),
        "mediumtext": ("mediumtext", False, False),
        "char": ("char", False, False),
        "decimal": ("decimal", False, False),
        "json": ("json", False, False),
    }

    norm_exp_base, exp_is_unsigned, exp_is_auto_inc = type_alias_map.get(exp_t, (exp_t, False, False))
    obs_is_unsigned = "unsigned" in obs_t.lower() or "unsigned" in (observed_extra or "").lower()
    norm_obs_base = obs_t.replace("unsigned", "").split("(")[0].strip()

    # Check auto_increment
    if exp_is_auto_inc and "auto_increment" not in (observed_extra or "").lower():
        caveats.append("AUTO_INCREMENT_MISSING_IN_LIVE")

    # Temporal Caveat: DATETIME vs TIMESTAMP
    if (norm_exp_base == "datetime" and norm_obs_base == "timestamp") or (norm_exp_base == "timestamp" and norm_obs_base == "datetime"):
        caveats.append("TIMEZONE_CONVERSION_BEHAVIOR_DIFFERS")

    # Sign Discrepancy Caveat
    if exp_is_unsigned and not obs_is_unsigned and norm_exp_base in ("bigint", "int", "tinyint", "smallint"):
        caveats.append("INTEGER_SIGN_DISCREPANCY")

    # Varchar length truncation risk
    if norm_exp_base == "varchar" and norm_obs_base == "varchar":
        exp_len = expected_length if expected_length is not None else 255
        obs_len = observed_length if observed_length is not None else 255
        if obs_len < exp_len:
            caveats.append("LENGTH_DISCREPANCY_TRUNCATION_RISK")

    # Nullability Relaxation Caveat
    if not expected_nullable and observed_nullable:
        caveats.append("NULLABILITY_RELAXED_IN_LIVE")
    elif expected_nullable and not observed_nullable and observed_default is None:
        # Incompatible: app expects nullable, but live requires non-null with no default
        return TypeEquivalenceResult(
            category="INCOMPATIBLE",
            caveats=["LIVE_COLUMN_STRICT_NOT_NULL_NO_DEFAULT"],
            confidence="HIGH",
            severity="HIGH",
            mismatch_direction=f"nullable({expected_nullable})_vs_strict_not_null",
        )

    # Boolean vs String encoded flag (e.g. char(1) for 'Y'/'N' vs boolean)
    if (norm_exp_base == "tinyint" and norm_obs_base == "char") or (norm_exp_base == "char" and norm_obs_base == "tinyint"):
        caveats.append("STRING_ENCODED_BOOLEAN_FLAG")

    # Major Type Incompatibility
    incompatible_pairs = {
        ("varchar", "int"), ("int", "varchar"),
        ("varchar", "bigint"), ("bigint", "varchar"),
        ("decimal", "int"), ("int", "decimal"),
        ("decimal", "varchar"), ("varchar", "decimal"),
        ("text", "date"), ("date", "text"),
        ("datetime", "int"), ("int", "datetime"),
    }
    if (norm_exp_base, norm_obs_base) in incompatible_pairs:
        return TypeEquivalenceResult(
            category="INCOMPATIBLE",
            caveats=["FUNDAMENTAL_TYPE_MISMATCH"],
            confidence="HIGH",
            severity="HIGH",
            mismatch_direction=f"{exp_t}_vs_{obs_t}",
        )

    # Collation checks (Latin1 vs utf8mb4)
    if observed_collation and "latin1" in observed_collation.lower():
        caveats.append(f"FOREIGN_COLLATION_DETECTED_{observed_collation}")

    # Determine final category
    if caveats:
        return TypeEquivalenceResult(
            category="COMPATIBLE_WITH_CAVEAT",
            caveats=caveats,
            confidence="HIGH",
            severity="MEDIUM" if any("TRUNCATION" in c or "SIGN" in c for c in caveats) else "INFO",
            mismatch_direction=f"{exp_t}_vs_{obs_t}",
        )

    # Equivalent
    if norm_exp_base == norm_obs_base or (norm_exp_base in ("tinyint", "bool") and norm_obs_base in ("tinyint", "bool")):
        return TypeEquivalenceResult(
            category="EQUIVALENT",
            caveats=[],
            confidence="HIGH",
            severity="INFO",
            mismatch_direction="MATCHED",
        )

    # Fallback to Compatible or Unverified
    return TypeEquivalenceResult(
        category="COMPATIBLE_WITH_CAVEAT",
        caveats=[f"TYPE_VARIANCE_{exp_t}_TO_{obs_t}"],
        confidence="MEDIUM",
        severity="INFO",
        mismatch_direction=f"{exp_t}_vs_{obs_t}",
    )


# ---------------------------------------------------------------------------
# Source 1: Child Repository Migration Files Extractor
# ---------------------------------------------------------------------------

def extract_repo_migrations(repo_path: Path) -> dict[str, Any]:
    """
    Extract table and column schema contracts statically from child repository Laravel migrations.
    Zero PHP execution. Strictly reads .php migration files via static tokenization/regex.
    """
    migrations_dir = repo_path / "database" / "migrations"
    if not migrations_dir.is_dir():
        return {
            "scanned_files_count": 0,
            "declared_tables": {},
            "parser_coverage": "NO_MIGRATIONS_DIRECTORY",
            "excluded_out_of_scope_migrations": [],
            "dynamic_constructs_found": [],
        }

    declared_tables: dict[str, TableEvidence] = {}
    excluded_migrations: list[dict[str, Any]] = []
    dynamic_constructs: list[dict[str, Any]] = []
    scanned_count = 0
    parse_errors = 0

    migration_files = sorted(migrations_dir.glob("*.php"))

    for mfile in migration_files:
        scanned_count += 1
        try:
            content = mfile.read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            parse_errors += 1
            continue

        # Check explicit connection: protected $connection = 'DailyIT';
        conn_match = re.search(r"protected\s+\$connection\s*=\s*['\"]([^'\"]+)['\"];", content)
        explicit_conn = conn_match.group(1) if conn_match else None

        # Check MSSQL indicator or sqlsrv
        is_mssql = False
        if explicit_conn and explicit_conn.lower() in ("dailyit", "sqlsrv", "sqlserver"):
            is_mssql = True
        elif "Latin1_General" in content or re.search(r"\[\w+\]", content) and "sqlsrv" in content.lower():
            is_mssql = True

        if is_mssql:
            excluded_migrations.append({
                "file_name": mfile.name,
                "connection": explicit_conn or "DailyIT",
                "driver": "MSSQL",
                "reason": "OUT_OF_SCOPE_DRIVER",
            })
            continue

        # Check dynamic loop pattern: foreach (['col1', 'col2'] as $var) { $table->dateTime($var, 6)->nullable(); }
        loop_matches = list(re.finditer(
            r"foreach\s*\(\s*\[(?P<items>[^\]]+)\]\s*as\s*\$(?P<var>\w+)\s*\)\s*\{(?P<body>[^\}]+)\}",
            content,
            re.DOTALL
        ))
        resolved_loop_statements: list[str] = []
        for lm in loop_matches:
            raw_items = lm.group("items")
            var_name = lm.group("var")
            loop_body = lm.group("body")
            # Extract quoted strings: 'created_at', 'updated_at'
            items = [s.strip("'\" \t\r\n") for s in re.findall(r"['\"]([^'\"]+)['\"]", raw_items)]
            if items:
                for item in items:
                    subst = re.sub(rf"\${var_name}\b", f"'{item}'", loop_body)
                    resolved_loop_statements.append(subst)
            else:
                dynamic_constructs.append({
                    "file_name": mfile.name,
                    "type": "DYNAMIC_LOOP_UNRESOLVED",
                    "snippet": lm.group(0)[:100],
                })

        # Check unresolvable dynamic constructs: DB::statement, DB::raw, foreach over variables
        if re.search(r"DB::statement\(|DB::unprepared\(", content):
            dynamic_constructs.append({
                "file_name": mfile.name,
                "type": "RAW_DB_STATEMENT",
                "snippet": "Contains DB::statement(...) call requiring manual review",
            })

        # Parse Schema::create('table_name', function (Blueprint $table) { ... })
        create_pattern = re.compile(
            r"Schema::(?:connection\(['\"][^'\"]+['\"]\)[\s\n]*->[\s\n]*)?create\(['\"]([^'\"]+)['\"],\s*function\s*\([^\)]*\)\s*\{(?P<body>.*?)\}\s*\);",
            re.DOTALL
        )
        for cm in create_pattern.finditer(content):
            table_name = cm.group(1).lower()
            body = cm.group("body") + "\n" + "\n".join(resolved_loop_statements)

            tbl = declared_tables.get(table_name)
            if not tbl:
                tbl = TableEvidence(
                    table_name=table_name,
                    table_type="BASE TABLE",
                    source_file=mfile.name,
                    connection_declared=explicit_conn or "mysql",
                    driver="mysql",
                )
                declared_tables[table_name] = tbl

            # Parse columns inside body
            _parse_blueprint_columns(body, tbl, mfile.name)

        # Parse Schema::table('table_name', function (Blueprint $table) { ... })
        alter_pattern = re.compile(
            r"Schema::(?:connection\(['\"][^'\"]+['\"]\)[\s\n]*->[\s\n]*)?table\(['\"]([^'\"]+)['\"],\s*function\s*\([^\)]*\)\s*\{(?P<body>.*?)\}\s*\);",
            re.DOTALL
        )
        for am in alter_pattern.finditer(content):
            table_name = am.group(1).lower()
            body = am.group("body") + "\n" + "\n".join(resolved_loop_statements)

            tbl = declared_tables.get(table_name)
            if not tbl:
                tbl = TableEvidence(
                    table_name=table_name,
                    table_type="BASE TABLE",
                    source_file=mfile.name,
                    connection_declared=explicit_conn or "mysql",
                    driver="mysql",
                )
                declared_tables[table_name] = tbl

            _parse_blueprint_columns(body, tbl, mfile.name)

    # Compute coverage status
    coverage = "COMPLETE"
    if dynamic_constructs:
        coverage = "PARTIAL_DYNAMIC_DEGRADED"
    elif parse_errors > 0:
        coverage = "PARTIAL_PARSE_ERRORS"

    return {
        "scanned_files_count": scanned_count,
        "declared_tables": {k: asdict(v) for k, v in declared_tables.items()},
        "parser_coverage": coverage,
        "excluded_out_of_scope_migrations": excluded_migrations,
        "dynamic_constructs_found": dynamic_constructs,
    }


def _parse_blueprint_columns(body: str, tbl: TableEvidence, file_name: str) -> None:
    """Helper to extract Blueprint column declarations from a closure body string."""
    # Split body into statements ending with ';'
    statements = [st.strip() for st in body.split(";") if st.strip()]

    for st in statements:
        # Check standard Blueprint calls: $table->method('col_name', args...)->modifiers...
        method_match = re.search(r"\$table->(?P<method>\w+)\((?P<args>[^\)]*)\)", st)
        if not method_match:
            continue

        method = method_match.group("method")
        args_raw = method_match.group("args")
        args = [a.strip("'\" \t\r\n") for a in re.findall(r"['\"]([^'\"]+)['\"]|\b\d+\b", args_raw)]

        # Handle macro helpers
        if method == "id":
            col_name = args[0] if args else "id"
            tbl.columns[col_name] = ColumnEvidence(
                name=col_name,
                data_type="bigIncrements",
                is_nullable=False,
                is_primary=True,
                extra="auto_increment",
                source_provenance=file_name,
            )
            tbl.primary_keys.append(col_name)
            continue
        elif method == "bigIncrements":
            col_name = args[0] if args else "id"
            tbl.columns[col_name] = ColumnEvidence(
                name=col_name,
                data_type="bigIncrements",
                is_nullable=False,
                is_primary=True,
                extra="auto_increment",
                source_provenance=file_name,
            )
            tbl.primary_keys.append(col_name)
            continue
        elif method == "increments":
            col_name = args[0] if args else "id"
            tbl.columns[col_name] = ColumnEvidence(
                name=col_name,
                data_type="increments",
                is_nullable=False,
                is_primary=True,
                extra="auto_increment",
                source_provenance=file_name,
            )
            tbl.primary_keys.append(col_name)
            continue
        elif method == "timestamps":
            for ts_col in ("created_at", "updated_at"):
                tbl.columns[ts_col] = ColumnEvidence(
                    name=ts_col,
                    data_type="timestamp",
                    is_nullable=True,
                    source_provenance=file_name,
                )
            continue
        elif method == "rememberToken":
            tbl.columns["remember_token"] = ColumnEvidence(
                name="remember_token",
                data_type="string",
                length=100,
                is_nullable=True,
                source_provenance=file_name,
            )
            continue
        elif method == "dropColumn":
            if args:
                col_to_drop = args[0]
                if col_to_drop in tbl.columns:
                    del tbl.columns[col_to_drop]
            continue

        if not args:
            continue

        col_name = args[0]
        length = None
        precision = None
        scale = None

        if method in ("string", "char"):
            if len(args) > 1 and args[1].isdigit():
                length = int(args[1])
            else:
                length = 255
        elif method == "decimal":
            if len(args) > 1 and args[1].isdigit():
                precision = int(args[1])
            if len(args) > 2 and args[2].isdigit():
                scale = int(args[2])

        is_nullable = "->nullable(" in st and "->nullable(false" not in st
        is_unique = "->unique(" in st
        is_primary = "->primary(" in st

        default_val = None
        default_match = re.search(r"->default\(([^)]+)\)", st)
        if default_match:
            raw_def = default_match.group(1).strip()
            default_val = raw_def.strip("'\"")

        col_ev = ColumnEvidence(
            name=col_name,
            data_type=method,
            length=length,
            precision=precision,
            scale=scale,
            is_nullable=is_nullable,
            is_primary=is_primary,
            is_unique=is_unique,
            default_value=default_val,
            source_provenance=file_name,
        )
        tbl.columns[col_name] = col_ev
        if is_primary:
            tbl.primary_keys.append(col_name)


# ---------------------------------------------------------------------------
# Source 3: Local Sandbox Initialization & Patch DDL Extractor
# ---------------------------------------------------------------------------

def extract_sandbox_init_ddl(ddl_path: Path) -> dict[str, Any]:
    """
    Statically extract database, table, view, and column definitions from sandbox SQL DDL files.
    Zero execution. Supports CREATE TABLE, CREATE VIEW, and ALTER TABLE statements.
    """
    if ddl_path.is_dir():
        sql_files = sorted(ddl_path.glob("*.sql"))
    elif ddl_path.is_file():
        sql_files = [ddl_path]
    else:
        return {"schemas": {}, "files_parsed": 0, "status": "FILE_NOT_FOUND"}

    schemas_data: dict[str, dict[str, Any]] = {}
    files_parsed = 0

    for sfile in sql_files:
        files_parsed += 1
        try:
            sql_text = sfile.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue

        current_schema = "sandbox_web_daily"  # default fallback

        # Clean comments
        lines = []
        for line in sql_text.splitlines():
            stripped = line.strip()
            if stripped.startswith("--") or stripped.startswith("/*") or stripped.startswith("*"):
                continue
            lines.append(line)
        cleaned_sql = "\n".join(lines)

        # Split into statements by delimiter ';'
        statements = [st.strip() for st in re.split(r";(?:\s*[\r\n]+|$)", cleaned_sql) if st.strip()]

        for stmt in statements:
            # 1. Check USE `schema`
            use_match = re.search(r"^\s*USE\s+[`'\"]?(\w+)[`'\"]?", stmt, re.IGNORECASE)
            if use_match:
                current_schema = use_match.group(1)
                schemas_data.setdefault(current_schema, {"tables": {}, "views": {}})
                continue

            # 2. Check CREATE DATABASE IF NOT EXISTS `schema`
            create_db_match = re.search(r"^\s*CREATE\s+DATABASE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`'\"]?(\w+)[`'\"]?", stmt, re.IGNORECASE)
            if create_db_match:
                db_name = create_db_match.group(1)
                schemas_data.setdefault(db_name, {"tables": {}, "views": {}})
                continue

            # 3. Check CREATE [OR REPLACE] VIEW `view_name` AS SELECT ...
            view_match = re.search(
                r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+(?:[`'\"]?(\w+)[`'\"]?\.)?[`'\"]?(\w+)[`'\"]?\s+AS\s+(.+)$",
                stmt,
                re.IGNORECASE | re.DOTALL
            )
            if view_match:
                v_schema = view_match.group(1) or current_schema
                v_name = view_match.group(2).lower()
                schemas_data.setdefault(v_schema, {"tables": {}, "views": {}})
                schemas_data[v_schema]["views"][v_name] = {
                    "view_name": v_name,
                    "table_type": "VIEW",
                    "source_file": sfile.name,
                }
                continue

            # 4. Check CREATE TABLE IF NOT EXISTS `table_name` (...)
            create_tbl_match = re.search(
                r"^\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:[`'\"]?(\w+)[`'\"]?\.)?[`'\"]?(\w+)[`'\"]?\s*\((?P<body>.+)\)(?P<tail>[^;]*)$",
                stmt,
                re.IGNORECASE | re.DOTALL
            )
            if create_tbl_match:
                t_schema = create_tbl_match.group(1) or current_schema
                t_name = create_tbl_match.group(2).lower()
                body = create_tbl_match.group("body")

                schemas_data.setdefault(t_schema, {"tables": {}, "views": {}})
                tbl_entry = {
                    "table_name": t_name,
                    "table_type": "BASE TABLE",
                    "columns": {},
                    "source_file": sfile.name,
                }

                # Parse column definitions inside body
                col_defs = _split_ddl_columns(body)
                for cdef in col_defs:
                    c_clean = cdef.strip()
                    # Skip PRIMARY KEY (`a`, `b`) or INDEX constraints
                    if re.match(r"^(?:PRIMARY\s+KEY|KEY|INDEX|UNIQUE\s+KEY|CONSTRAINT)\b", c_clean, re.IGNORECASE):
                        continue

                    col_match = re.match(r"^[`'\"]?(\w+)[`'\"]?\s+([A-Za-z0-9_]+(?:\s*\([^)]+\))?(?:\s+UNSIGNED)?)(.*)$", c_clean, re.IGNORECASE)
                    if col_match:
                        col_name = col_match.group(1)
                        data_type_raw = col_match.group(2).strip()
                        modifiers = col_match.group(3).strip()

                        is_primary = "PRIMARY KEY" in modifiers.upper()
                        is_nullable = "NOT NULL" not in modifiers.upper()
                        is_auto_inc = "AUTO_INCREMENT" in modifiers.upper()
                        is_unique = "UNIQUE" in modifiers.upper()

                        default_val = None
                        def_m = re.search(r"DEFAULT\s+([^,\s]+)", modifiers, re.IGNORECASE)
                        if def_m:
                            default_val = def_m.group(1).strip("'\"")

                        tbl_entry["columns"][col_name] = {
                            "name": col_name,
                            "data_type": data_type_raw,
                            "is_nullable": is_nullable,
                            "is_primary": is_primary,
                            "is_unique": is_unique,
                            "default_value": default_val,
                            "extra": "auto_increment" if is_auto_inc else "",
                        }

                schemas_data[t_schema]["tables"][t_name] = tbl_entry
                continue

            # 5. Check ALTER TABLE `table_name` ADD COLUMN ...
            alter_match = re.search(
                r"^\s*ALTER\s+TABLE\s+(?:[`'\"]?(\w+)[`'\"]?\.)?[`'\"]?(\w+)[`'\"]?\s+ADD\s+(?:COLUMN\s+)?(.+)$",
                stmt,
                re.IGNORECASE | re.DOTALL
            )
            if alter_match:
                a_schema = alter_match.group(1) or current_schema
                a_name = alter_match.group(2).lower()
                a_body = alter_match.group(3).strip()

                schemas_data.setdefault(a_schema, {"tables": {}, "views": {}})
                tbl_entry = schemas_data[a_schema]["tables"].setdefault(a_name, {
                    "table_name": a_name,
                    "table_type": "BASE TABLE",
                    "columns": {},
                    "source_file": sfile.name,
                })

                # Split multiple column additions if present: ADD COLUMN a INT, ADD COLUMN b VARCHAR(50)
                add_segments = [s.strip() for s in re.split(r",\s*(?:ADD\s+(?:COLUMN\s+)?)?", a_body, flags=re.IGNORECASE)]
                for seg in add_segments:
                    col_match = re.match(r"^[`'\"]?(\w+)[`'\"]?\s+([A-Za-z0-9_]+(?:\s*\([^)]+\))?)(.*)$", seg)
                    if col_match:
                        c_name = col_match.group(1)
                        c_type = col_match.group(2).strip()
                        tbl_entry["columns"][c_name] = {
                            "name": c_name,
                            "data_type": c_type,
                            "is_nullable": True,
                            "is_primary": False,
                            "is_unique": False,
                            "default_value": None,
                            "extra": "",
                        }

    return {
        "schemas": schemas_data,
        "files_parsed": files_parsed,
        "status": "PARSED_SUCCESSFULLY",
    }


def _split_ddl_columns(body: str) -> list[str]:
    """Helper to split CREATE TABLE column definitions while preserving parenthesized types like DECIMAL(18, 4)."""
    parts = []
    current = []
    depth = 0
    for ch in body:
        if ch == "(":
            depth += 1
            current.append(ch)
        elif ch == ")":
            depth -= 1
            current.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
    if current:
        parts.append("".join(current).strip())
    return [p for p in parts if p]


# ---------------------------------------------------------------------------
# Source 4 & Source 2: Live Sandbox MySQL Schema & Migration Tracker Extractor
# ---------------------------------------------------------------------------

def extract_live_schema_via_cli(
    schema: str,
    mysql_bin: str | None = None,
    host: str = "127.0.0.1",
    port: int = 3306,
    timeout_seconds: float = 5.0,
) -> dict[str, Any]:
    """
    Safely extract live schema metadata from MySQL port 3306 via the managed MySQL CLI client.
    Strictly read-only: fixed SELECT statements on information_schema only.
    Enforces allowlisting, timeout, shell=False, and credential redaction.
    """
    # 1. Allowlist Check
    if schema not in ALLOWLISTED_SANDBOX_SCHEMAS:
        return {
            "status": "REJECTED_NON_ALLOWLISTED_SCHEMA",
            "schema": schema,
            "error": f"Schema '{schema}' is not in ALLOWLISTED_SANDBOX_SCHEMAS.",
            "probe_health": "REJECTED",
            "tables": {},
            "table_count": 0,
        }

    # 2. Resolve Binary
    bin_path = resolve_mysql_binary(mysql_bin)
    if not bin_path:
        return {
            "status": "MYSQL_CLI_NOT_FOUND",
            "schema": schema,
            "error": "Managed MySQL CLI binary could not be resolved.",
            "probe_health": "UNAVAILABLE",
            "tables": {},
            "table_count": 0,
        }

    # 3. Fixed, Safe SQL Query (Strictly information_schema SELECTs)
    # Uses session transaction read-only protection
    query = (
        f"SET SESSION TRANSACTION READ ONLY; "
        f"SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES "
        f"WHERE TABLE_SCHEMA = '{schema}' ORDER BY TABLE_NAME; "
        f"SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, DATA_TYPE, COLUMN_TYPE, IS_NULLABLE, "
        f"COLUMN_DEFAULT, COLUMN_KEY, EXTRA, COLLATION_NAME, GENERATION_EXPRESSION "
        f"FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = '{schema}' ORDER BY TABLE_NAME, ORDINAL_POSITION;"
    )

    cmd = [
        bin_path,
        "-u", "root",
        "-h", host,
        "-P", str(port),
        "-B",  # Batch mode (tab-separated)
        "-e", query,
    ]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "status": "TIMEOUT",
            "schema": schema,
            "error": f"MySQL CLI query timed out after {timeout_seconds}s.",
            "probe_health": "UNHEALTHY",
            "tables": {},
            "table_count": 0,
        }
    except Exception as e:
        return {
            "status": "SUBPROCESS_ERROR",
            "schema": schema,
            "error": f"Failed to execute MySQL CLI: {str(e)}",
            "probe_health": "UNHEALTHY",
            "tables": {},
            "table_count": 0,
        }

    if proc.returncode != 0:
        clean_err = proc.stderr.strip()
        # Redact any accidental credential leak
        clean_err = re.sub(r"using password:\s*(YES|NO)", "using password: [REDACTED]", clean_err)
        return {
            "status": "CLI_ERROR",
            "schema": schema,
            "error": clean_err,
            "probe_health": "UNHEALTHY",
            "tables": {},
            "table_count": 0,
        }

    # 4. Parse TSV Output
    lines = proc.stdout.splitlines()
    tables_map: dict[str, dict[str, Any]] = {}

    current_section = 0  # 1 = TABLES, 2 = COLUMNS
    for line in lines:
        parts = line.split("\t")
        if not parts:
            continue

        if parts[0] == "TABLE_SCHEMA" and len(parts) >= 3 and parts[2] == "TABLE_TYPE":
            current_section = 1
            continue
        elif parts[0] == "TABLE_SCHEMA" and len(parts) >= 4 and parts[2] == "COLUMN_NAME":
            current_section = 2
            continue

        if current_section == 1 and len(parts) >= 3:
            t_name = parts[1].lower()
            t_type = parts[2]
            tables_map[t_name] = {
                "table_name": t_name,
                "table_type": t_type,
                "columns": {},
            }
        elif current_section == 2 and len(parts) >= 9:
            t_name = parts[1].lower()
            c_name = parts[2]
            data_type = parts[3]
            column_type = parts[4]
            is_nullable = parts[5].upper() == "YES"
            default_val = parts[6] if parts[6] != "NULL" else None
            col_key = parts[7]
            extra = parts[8]
            collation = parts[9] if len(parts) > 9 and parts[9] != "NULL" else None
            gen_expr = parts[10] if len(parts) > 10 and parts[10] != "NULL" else None

            # Extract length if present: varchar(255)
            length = None
            len_m = re.search(r"\((\d+)\)", column_type)
            if len_m:
                length = int(len_m.group(1))

            tbl_entry = tables_map.setdefault(t_name, {
                "table_name": t_name,
                "table_type": "BASE TABLE",
                "columns": {},
            })

            tbl_entry["columns"][c_name] = {
                "name": c_name,
                "data_type": data_type,
                "column_type": column_type,
                "length": length,
                "is_nullable": is_nullable,
                "default_value": default_val,
                "is_primary": "PRI" in col_key,
                "is_unique": "UNI" in col_key,
                "extra": extra,
                "collation": collation,
                "generation_expression": gen_expr,
            }

    return {
        "status": "LIVE_EXTRACTED_SUCCESSFULLY",
        "schema": schema,
        "host": host,
        "port": port,
        "connection_identity": "root@localhost",
        "engine_level_readonly_enforced": False,  # Transparently report root grant limitation
        "client_enforced_readonly": True,
        "enforcement_method": "Client-Enforced Behavioral Restrictions",
        "connection_grant_limitation": "MySQL root connection has full administrative write grants at database engine level; procedural client-side enforcement only, no engine-level role protection",
        "probe_health": "HEALTHY",
        "tables": tables_map,
        "table_count": len(tables_map),
    }


def extract_migration_tracking(
    schema: str,
    mysql_bin: str | None = None,
    host: str = "127.0.0.1",
    port: int = 3306,
    timeout_seconds: float = 5.0,
) -> dict[str, Any]:
    """
    Extract applied migration ledger records from the migrations table in target MySQL schema.
    Returns TRACKER_PRESENT, TRACKER_ABSENT, or TRACKER_UNVERIFIED.
    """
    if schema not in ALLOWLISTED_SANDBOX_SCHEMAS:
        return {
            "status": "TRACKER_UNVERIFIED",
            "schema": schema,
            "error": "Non-allowlisted schema",
            "applied_migrations": [],
            "applied_count": 0,
        }

    bin_path = resolve_mysql_binary(mysql_bin)
    if not bin_path:
        return {
            "status": "TRACKER_UNVERIFIED",
            "schema": schema,
            "error": "MySQL CLI not found",
            "applied_migrations": [],
            "applied_count": 0,
        }

    # First check if table `migrations` exists
    query = (
        f"SET SESSION TRANSACTION READ ONLY; "
        f"SELECT COUNT(*) FROM information_schema.TABLES "
        f"WHERE TABLE_SCHEMA = '{schema}' AND TABLE_NAME = 'migrations';"
    )
    cmd = [bin_path, "-u", "root", "-h", host, "-P", str(port), "-B", "-e", query]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_seconds, shell=False)
        if proc.returncode != 0:
            return {
                "status": "TRACKER_UNVERIFIED",
                "schema": schema,
                "error": proc.stderr.strip(),
                "applied_migrations": [],
                "applied_count": 0,
            }

        lines = proc.stdout.splitlines()
        count_exists = int(lines[-1].strip()) if lines and lines[-1].strip().isdigit() else 0
        if count_exists == 0:
            return {
                "status": "TRACKER_ABSENT",
                "schema": schema,
                "applied_migrations": [],
                "applied_count": 0,
            }

        # Table exists, read rows
        rows_query = (
            f"SET SESSION TRANSACTION READ ONLY; "
            f"SELECT id, migration, batch FROM `{schema}`.`migrations` ORDER BY id ASC;"
        )
        proc_rows = subprocess.run(
            [bin_path, "-u", "root", "-h", host, "-P", str(port), "-B", "-e", rows_query],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            shell=False,
        )
        if proc_rows.returncode != 0:
            return {
                "status": "TRACKER_UNVERIFIED",
                "schema": schema,
                "error": proc_rows.stderr.strip(),
                "applied_migrations": [],
                "applied_count": 0,
            }

        records = []
        for rline in proc_rows.stdout.splitlines()[1:]:
            parts = rline.split("\t")
            if len(parts) >= 3 and parts[0].isdigit():
                records.append({
                    "id": int(parts[0]),
                    "migration": parts[1],
                    "batch": int(parts[2]) if parts[2].isdigit() else 1,
                })

        return {
            "status": "TRACKER_PRESENT",
            "schema": schema,
            "applied_migrations": records,
            "applied_count": len(records),
        }

    except Exception as e:
        return {
            "status": "TRACKER_UNVERIFIED",
            "schema": schema,
            "error": str(e),
            "applied_migrations": [],
            "applied_count": 0,
        }


# ---------------------------------------------------------------------------
# Comparator: 4-Way Database Contract Comparator
# ---------------------------------------------------------------------------

def compare_database_contracts(
    workspace_id: str,
    database_resource_id: str,
    schema_name: str,
    repo_ev: dict[str, Any],
    tracking_ev: dict[str, Any],
    ddl_ev: dict[str, Any],
    live_ev: dict[str, Any],
) -> dict[str, Any]:
    """
    Perform 4-way contract comparison across:
    1. Repository Migration Evidence
    2. Migration Tracking Evidence
    3. Initialization DDL Evidence
    4. Live MySQL Schema Evidence

    Enforces H2.2-A.1 Refinements:
    - Never infer migration failure from TRACKER_ABSENT.
    - Decouple migration tracking from schema provisioning.
    - Preserves OBJECT_PROVISIONED_WITHOUT_MIGRATION_RECORD.
    - Four-tier type equivalence.
    - Generates stable, deterministic finding identities.
    """
    tracking_status = tracking_ev.get("status", "TRACKER_UNVERIFIED")
    if tracking_status == "TRACKER_ABSENT":
        tracking_evaluation = "MIGRATION_TRACKING_UNAVAILABLE"
    elif tracking_status == "TRACKER_UNVERIFIED":
        tracking_evaluation = "MIGRATION_TRACKING_UNVERIFIED"
    elif tracking_status == "TRACKER_PRESENT":
        tracking_evaluation = "MIGRATION_TRACKING_AVAILABLE"
    else:
        tracking_evaluation = "MIGRATION_TRACKING_UNVERIFIED"

    # Evaluate Schema Provisioning Status
    schema_ddl_tables = ddl_ev.get("schemas", {}).get(schema_name, {}).get("tables", {})
    schema_ddl_views = ddl_ev.get("schemas", {}).get(schema_name, {}).get("views", {})
    live_tables = live_ev.get("tables", {})

    provisioning_status = "PROVISIONING_UNKNOWN"
    if schema_ddl_tables or schema_ddl_views:
        if not live_tables:
            provisioning_status = "STATIC_DDL_AVAILABLE"
        else:
            # Check match
            all_live_names = set(live_tables.keys())
            all_ddl_names = set(schema_ddl_tables.keys()) | set(schema_ddl_views.keys())
            if all_live_names.issubset(all_ddl_names) and all_ddl_names.issubset(all_live_names):
                provisioning_status = "STATIC_DDL_MATCHED"
            else:
                provisioning_status = "STATIC_DDL_PARTIALLY_MATCHED"

    findings: list[DatabaseDriftFinding] = []
    aligned_tables: list[str] = []

    repo_tables = repo_ev.get("declared_tables", {})

    # Gather union of table names across repo, DDL, and live
    all_table_keys = set(repo_tables.keys()) | set(schema_ddl_tables.keys()) | set(live_tables.keys())

    for t_name in sorted(all_table_keys):
        in_repo = t_name in repo_tables
        in_ddl = t_name in schema_ddl_tables or t_name in schema_ddl_views
        in_live = t_name in live_tables

        finding_prefix = f"{workspace_id}:{database_resource_id}:{schema_name}:TABLE:{t_name}"

        # 1. Full 3-way alignment
        if in_repo and in_ddl and in_live:
            aligned_tables.append(t_name)
        elif in_repo and in_live and not in_ddl:
            # Table in Repo & Live, but missing in Init DDL
            findings.append(DatabaseDriftFinding(
                finding_id=f"{finding_prefix}:INIT_DDL_DEFICIENT",
                workspace_id=workspace_id,
                database_resource_id=database_resource_id,
                schema_name=schema_name,
                object_type="TABLE",
                object_name=t_name,
                drift_dimension="PRESENCE",
                classification_code="INIT_DDL_DEFICIENT",
                severity="MEDIUM",
                confidence="HIGH",
                message=f"Table '{t_name}' is declared in repo migrations and exists in live DB, but is missing from sandbox init DDL.",
                expected_definition={"in_repo": True, "in_live": True},
                observed_definition={"in_ddl": False},
                provenance={"repo_file": repo_tables[t_name].get("source_file", "")},
            ))
        elif in_repo and not in_live:
            # Table declared in Repo Migration but missing in Live MySQL
            findings.append(DatabaseDriftFinding(
                finding_id=f"{finding_prefix}:LIVE_TABLE_MISSING",
                workspace_id=workspace_id,
                database_resource_id=database_resource_id,
                schema_name=schema_name,
                object_type="TABLE",
                object_name=t_name,
                drift_dimension="PRESENCE",
                classification_code="LIVE_TABLE_MISSING",
                severity="HIGH",
                confidence="HIGH",
                message=f"Table '{t_name}' declared in repo migration '{repo_tables[t_name].get('source_file')}' is missing from live schema.",
                expected_definition=repo_tables[t_name],
                observed_definition={"in_live": False},
                provenance={"repo_file": repo_tables[t_name].get("source_file", "")},
            ))
        elif not in_repo and in_live and not in_ddl:
            # Live extra table (ad-hoc development object)
            findings.append(DatabaseDriftFinding(
                finding_id=f"{finding_prefix}:LIVE_EXTRA_OBJECT",
                workspace_id=workspace_id,
                database_resource_id=database_resource_id,
                schema_name=schema_name,
                object_type="TABLE",
                object_name=t_name,
                drift_dimension="PRESENCE",
                classification_code="LIVE_EXTRA_OBJECT",
                severity="LOW",
                confidence="HIGH",
                message=f"Table '{t_name}' exists in live schema but has no definition in repo migrations or init DDL.",
                expected_definition={"in_repo": False, "in_ddl": False},
                observed_definition=live_tables[t_name],
                provenance={"live_schema": schema_name},
            ))
        elif not in_repo and in_live and in_ddl:
            # Physical object provisioned via DDL without child repo migration
            # E.g. centralized tables like users or SAP B1 staging tables
            pass

        # 2. Check Migration Tracking vs Physical Presence (H2.2-C.2 Remediation A)
        # Per-object OBJECT_PROVISIONED_WITHOUT_MIGRATION_RECORD is ONLY emitted when TRACKER_PRESENT
        if tracking_status == "TRACKER_PRESENT" and in_live:
            if in_repo:
                tbl_meta = repo_tables.get(t_name, {})
                src_file = tbl_meta.get("source_file", "")
                mig_id = Path(src_file).stem if src_file else ""

                applied_mig_ids = {
                    m.get("migration", "")
                    for m in tracking_ev.get("applied_migrations", [])
                }

                if mig_id and applied_mig_ids:
                    # Verified check: migration identity is confirmed absent from ledger
                    if mig_id not in applied_mig_ids:
                        findings.append(DatabaseDriftFinding(
                            finding_id=f"{finding_prefix}:OBJECT_PROVISIONED_WITHOUT_MIGRATION_RECORD",
                            workspace_id=workspace_id,
                            database_resource_id=database_resource_id,
                            schema_name=schema_name,
                            object_type="TABLE",
                            object_name=t_name,
                            drift_dimension="MIGRATION_RECORD",
                            classification_code="OBJECT_PROVISIONED_WITHOUT_MIGRATION_RECORD",
                            severity="INFO",
                            confidence="HIGH",
                            message=f"Table '{t_name}' physically exists in live schema, but its declaring migration '{mig_id}' has no execution record in the ledger.",
                            expected_definition={"migration_identity": mig_id, "migration_tracked": True},
                            observed_definition={"migration_identity": mig_id, "migration_tracked": False, "physical_presence": True},
                            provenance={"source_file": src_file, "schema": schema_name},
                        ))
                else:
                    # Ambiguous object-to-migration provenance degrades to UNVERIFIED with review recommendation
                    findings.append(DatabaseDriftFinding(
                        finding_id=f"{finding_prefix}:MIGRATION_RECORD_UNVERIFIED",
                        workspace_id=workspace_id,
                        database_resource_id=database_resource_id,
                        schema_name=schema_name,
                        object_type="TABLE",
                        object_name=t_name,
                        drift_dimension="MIGRATION_RECORD",
                        classification_code="MIGRATION_RECORD_UNVERIFIED",
                        severity="INFO",
                        confidence="LOW",
                        review_recommendation="NEEDS_REVIEW",
                        message=f"Table '{t_name}' physical presence verified, but object-to-migration ledger relationship is ambiguous.",
                        expected_definition={"migration_identity": mig_id},
                        observed_definition={"physical_presence": True},
                        provenance={"source_file": src_file, "schema": schema_name},
                    ))
            elif not in_ddl:
                # In live, but not in repo and not in DDL (LIVE_EXTRA_OBJECT already handled above)
                pass
            # If in_ddl and not in_repo: static SQL provisioning object, evaluated via provisioning evidence, not Laravel migration records!

        # 3. Column-Level Equivalence Evaluation
        if in_repo and in_live:
            repo_cols = repo_tables[t_name].get("columns", {})
            live_cols = live_tables[t_name].get("columns", {})

            for c_name, exp_c in repo_cols.items():
                col_finding_prefix = f"{workspace_id}:{database_resource_id}:{schema_name}:COLUMN:{t_name}.{c_name}"

                # Match column name case-insensitively
                obs_c = next((v for k, v in live_cols.items() if k.lower() == c_name.lower()), None)

                if not obs_c:
                    findings.append(DatabaseDriftFinding(
                        finding_id=f"{col_finding_prefix}:LIVE_COLUMN_MISSING",
                        workspace_id=workspace_id,
                        database_resource_id=database_resource_id,
                        schema_name=schema_name,
                        object_type="COLUMN",
                        object_name=f"{t_name}.{c_name}",
                        drift_dimension="PRESENCE",
                        classification_code="LIVE_COLUMN_MISSING",
                        severity="HIGH",
                        confidence="HIGH",
                        message=f"Column '{c_name}' in table '{t_name}' declared in migration is missing from live schema.",
                        expected_definition=exp_c,
                        observed_definition={"in_live": False},
                        provenance={"source_file": exp_c.get("source_provenance", "")},
                    ))
                else:
                    # Evaluate Type Equivalence
                    eq_res = evaluate_type_equivalence(
                        expected_type=exp_c.get("data_type", ""),
                        expected_length=exp_c.get("length"),
                        expected_nullable=exp_c.get("is_nullable", True),
                        expected_default=exp_c.get("default_value"),
                        observed_type=obs_c.get("data_type", ""),
                        observed_length=obs_c.get("length"),
                        observed_nullable=obs_c.get("is_nullable", True),
                        observed_default=obs_c.get("default_value"),
                        observed_extra=obs_c.get("extra", ""),
                        observed_collation=obs_c.get("collation"),
                        observed_generation_expression=obs_c.get("generation_expression"),
                    )

                    if eq_res.category in ("INCOMPATIBLE", "COMPATIBLE_WITH_CAVEAT", "UNVERIFIED"):
                        findings.append(DatabaseDriftFinding(
                            finding_id=f"{col_finding_prefix}:{eq_res.category}",
                            workspace_id=workspace_id,
                            database_resource_id=database_resource_id,
                            schema_name=schema_name,
                            object_type="COLUMN",
                            object_name=f"{t_name}.{c_name}",
                            drift_dimension="TYPE",
                            classification_code=f"TYPE_DRIFT_{eq_res.category}",
                            severity=eq_res.severity,
                            confidence=eq_res.confidence,
                            review_recommendation=eq_res.review_recommendation,
                            message=f"Column '{t_name}.{c_name}' type comparison resulted in {eq_res.category} (Caveats: {', '.join(eq_res.caveats) or 'None'}).",
                            expected_definition=exp_c,
                            observed_definition=obs_c,
                            provenance={"caveats": eq_res.caveats, "direction": eq_res.mismatch_direction},
                        ))

    # Compute Evidence Hash deterministically
    raw_hash_content = json.dumps({
        "schema": schema_name,
        "tracking_status": tracking_status,
        "tracking_evaluation": tracking_evaluation,
        "provisioning_status": provisioning_status,
        "findings_count": len(findings),
        "aligned_count": len(aligned_tables),
        "aligned_tables": sorted(aligned_tables),
        "finding_ids": sorted([f.finding_id for f in findings]),
    }, sort_keys=True)
    evidence_hash = hashlib.sha256(raw_hash_content.encode("utf-8")).hexdigest()

    return {
        "schema_name": schema_name,
        "database_resource_id": database_resource_id,
        "migration_tracking_status": tracking_status,
        "migration_tracking_evaluation": tracking_evaluation,
        "schema_provisioning_evidence": provisioning_status,
        "comparison_status": "COMPLETED",
        "evidence_hash": evidence_hash,
        "aligned_tables_count": len(aligned_tables),
        "drift_findings_count": len(findings),
        "aligned_tables": sorted(aligned_tables),
        "findings": [asdict(f) for f in findings],
    }


# ---------------------------------------------------------------------------
# Workspace Orchestration: Full Workspace Database Contract Audit
# ---------------------------------------------------------------------------

def audit_workspace_database_contracts(
    db: Session,
    workspace_id: str,
    auto_probe_live: bool = True,
    mysql_bin: str | None = None,
) -> dict[str, Any]:
    """
    Orchestrate full database contract audit across all allowlisted database resources in the workspace.
    Zero repository or database mutations.
    """
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        return {"error": f"Workspace {workspace_id} not found", "status": "WORKSPACE_NOT_FOUND"}

    # Find registered DATABASE resources in workspace
    db_resources = (
        db.query(Resource)
        .join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id)
        .filter(
            WorkspaceResource.workspace_id == workspace_id,
            Resource.resource_type == "DATABASE",
        )
        .all()
    )

    # Find REPOSITORY resources to map primary owners
    repo_resources = (
        db.query(Resource)
        .join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id)
        .filter(
            WorkspaceResource.workspace_id == workspace_id,
            Resource.resource_type == "REPOSITORY",
        )
        .all()
    )
    repo_by_name = {r.canonical_name: r for r in repo_resources}

    # Locate sandbox DDL files
    ddl_dir = Path("C:/laragon/www/local-sandbox/database")
    ddl_evidence = extract_sandbox_init_ddl(ddl_dir) if ddl_dir.is_dir() else {"schemas": {}, "files_parsed": 0}

    schema_reports: list[dict[str, Any]] = []
    total_findings = 0
    total_aligned = 0
    probed_count = 0

    for db_res in sorted(db_resources, key=lambda x: x.canonical_name):
        sname = db_res.canonical_name
        if sname not in ALLOWLISTED_SANDBOX_SCHEMAS:
            continue

        # Identify primary owner repository
        owner_repo_name = next((rname for rname, s in REPO_PRIMARY_SCHEMA_MAP.items() if s == sname), None)
        owner_repo_res = repo_by_name.get(owner_repo_name) if owner_repo_name else None

        # 1. Extract Repo Migrations
        if owner_repo_res and owner_repo_res.physical_path and Path(owner_repo_res.physical_path).is_dir():
            repo_ev = extract_repo_migrations(Path(owner_repo_res.physical_path))
        else:
            repo_ev = {
                "scanned_files_count": 0,
                "declared_tables": {},
                "parser_coverage": "NO_PRIMARY_OWNER_MIGRATIONS",
                "excluded_out_of_scope_migrations": [],
                "dynamic_constructs_found": [],
            }

        # 2. Extract Migration Tracking & Live Schema
        if auto_probe_live:
            tracking_ev = extract_migration_tracking(schema=sname, mysql_bin=mysql_bin)
            live_ev = extract_live_schema_via_cli(schema=sname, mysql_bin=mysql_bin)
            probed_count += 1
        else:
            tracking_ev = {"status": "TRACKER_UNVERIFIED", "applied_migrations": [], "applied_count": 0}
            live_ev = {"status": "PROBE_SKIPPED", "tables": {}, "table_count": 0, "probe_health": "OFFLINE"}

        # 3. Compare Contracts
        comparison = compare_database_contracts(
            workspace_id=workspace_id,
            database_resource_id=db_res.id,
            schema_name=sname,
            repo_ev=repo_ev,
            tracking_ev=tracking_ev,
            ddl_ev=ddl_evidence,
            live_ev=live_ev,
        )

        total_findings += comparison["drift_findings_count"]
        total_aligned += comparison["aligned_tables_count"]

        schema_reports.append({
            "schema_name": sname,
            "database_resource_id": db_res.id,
            "primary_owner_repository": owner_repo_name or "SHARED_ECOSYSTEM_RESOURCE",
            "primary_ownership_status": REPO_OWNERSHIP_METADATA.get(owner_repo_name, {}).get("ownership", "SHARED_RESOURCE") if owner_repo_name else "SHARED_RESOURCE",
            "repo_migration_evidence": {
                "scanned_files_count": repo_ev.get("scanned_files_count", 0),
                "declared_tables_count": len(repo_ev.get("declared_tables", {})),
                "parser_coverage": repo_ev.get("parser_coverage", "UNKNOWN"),
                "excluded_out_of_scope_migrations": repo_ev.get("excluded_out_of_scope_migrations", []),
            },
            "migration_tracking_status": comparison["migration_tracking_status"],
            "migration_tracking_evaluation": comparison["migration_tracking_evaluation"],
            "schema_provisioning_evidence": comparison["schema_provisioning_evidence"],
            "live_schema_evidence": {
                "probe_health": live_ev.get("probe_health", "OFFLINE"),
                "live_tables_count": live_ev.get("table_count", 0),
                "engine_level_readonly_enforced": live_ev.get("engine_level_readonly_enforced", False),
                "client_enforced_readonly": live_ev.get("client_enforced_readonly", True),
                "enforcement_method": live_ev.get("enforcement_method", "Client-Enforced Behavioral Restrictions"),
                "connection_grant_limitation": live_ev.get("connection_grant_limitation", "MySQL root connection has full administrative write grants at database engine level; procedural client-side enforcement only, no engine-level role protection"),
            },
            "comparison": comparison,
        })

    # Workspace overall audit digest
    overall_hash = hashlib.sha256(
        json.dumps([s["comparison"]["evidence_hash"] for s in schema_reports], sort_keys=True).encode("utf-8")
    ).hexdigest()

    return {
        "workspace_id": workspace_id,
        "scanned_schemas_count": len(schema_reports),
        "live_probed_schemas_count": probed_count,
        "total_aligned_tables": total_aligned,
        "total_drift_findings": total_findings,
        "overall_evidence_hash": overall_hash,
        "repository_mappings": REPO_OWNERSHIP_METADATA,
        "audit_timestamp": datetime.now(timezone.utc).isoformat(),
        "schemas": schema_reports,
    }
