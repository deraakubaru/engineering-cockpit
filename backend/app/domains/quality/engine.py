"""
Phase 4 — Quality, Testing & Validation Center Engine.
Aligned with:
- ADR-030 (Test & Build Orchestration + SQL Portability Linter Integration)
- ADR-034 (Secret Redaction in Test & Build Output)
- ADR-036 (Modular Adapter SDK & Capability Manifest)
- ADR-037 (3-Tier Adapter Trust Policy: OFFICIAL, VERIFIED, LOCAL_CUSTOM)
- ADR-049 (Explicit Toolchain Binary Resolver — Laragon PHP 8.3.30 with pdo_sqlite)
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
import uuid
from typing import Any
from sqlalchemy.orm import Session

from app.adapters.git_adapter import (
    capture_git_evidence_fingerprint,
    evaluate_test_evidence_freshness,
)
from app.adapters.process_adapter import detect_toolchains
from app.core.config import settings
from app.core.security import sanitize_payload
from app.core.workspace_scope import get_resource_workspace_map, resolve_workspace_resource_ids
from app.db.models import AuditLog, HistoricalEvent, Resource, ResourceCurrentState
from app.domains.actions.orchestrator import execute_controlled_action
from app.domains.graph.impact import analyze_resource_impact

WORKSPACE_ROOT = Path("C:/laragon/www")
TEST_REGISTRY_SCRIPT = WORKSPACE_ROOT / "local-sandbox" / "scripts" / "test-runner-registry.cjs"
SQL_LINTER_SCRIPT = WORKSPACE_ROOT / "local-sandbox" / "scripts" / "check-sql-portability.cjs"
TEST_HISTORY_FILE = settings.data_dir / "test_runs_history.json"
CUSTOM_ADAPTERS_FILE = settings.data_dir / "custom_adapters.json"

UNIT_TEST_TIMEOUT_SEC = 45.0
SQL_LINTER_TIMEOUT_SEC = 20.0
PREFLIGHT_BATCH_TIMEOUT_SEC = 120.0
MAX_PREFLIGHT_BATCH_REPOS = 3
MAX_RAW_OUTPUT_CHARS = 65536
_TEST_FILTER_RE = re.compile(r"^[A-Za-z0-9_.:/\\ -]+$")

_RUNNER_EXEC_LOCK = threading.Lock()
_HISTORY_FILE_LOCK = threading.Lock()
_ACTIVE_STATE_LOCK = threading.Lock()
_ACTIVE_PROC: subprocess.Popen[str] | None = None
_ACTIVE_RUNNER_STATE: dict[str, Any] = {
    "state": "IDLE",
    "running": False,
    "run_id": None,
    "preflight_run_id": None,
    "repo_name": None,
    "pid": None,
    "started_at": None,
    "cancel_requested": False,
}


class RunnerBusyError(RuntimeError):
    """Raised when a test or Pre-Flight execution request overlaps an active runner (HTTP 409)."""


def get_runner_execution_status() -> dict[str, Any]:
    """Return read-only live status of the sequential Quality/Pre-Flight runner (Phase C0.B)."""
    with _ACTIVE_STATE_LOCK:
        return dict(_ACTIVE_RUNNER_STATE)

# Canonical fallback mirror of local-sandbox/scripts/test-runner-registry.cjs (ADR-030)
CANONICAL_TEST_REGISTRY: dict[str, dict[str, str]] = {
    "backend-audit": {
        "domain": "Internal Operational Audit & Compliance Engine",
        "techStack": "PHP ^8.2, Laravel 12",
        "testFramework": "PHPUnit 11",
        "testCommand": "vendor/bin/phpunit",
        "altTestCommand": "php artisan test",
        "buildCommand": "N/A",
        "testDbTier": "SQLite In-Memory (:memory:)",
        "configFile": "phpunit.xml",
        "notes": "Pure in-memory SQLite testing. Zero external network dependency.",
    },
    "backend-finance-daily": {
        "domain": "Bank Recon (Mandiri, BCA SNAP), MID EDC, MDR, Outgoing",
        "techStack": "PHP ^8.2, Laravel 12",
        "testFramework": "PHPUnit 11",
        "testCommand": "vendor/bin/phpunit",
        "altTestCommand": "php artisan test",
        "buildCommand": "N/A",
        "testDbTier": "SQLite In-Memory (:memory:)",
        "configFile": "phpunit.xml",
        "notes": "Do not run stored procedure tests against SQLite without synthetic mocks.",
    },
    "backend-it-daily": {
        "domain": "CCTV Wall Monitoring, Mekari Qontak, SSE, n8n AI",
        "techStack": "PHP ^8.2, Laravel 12",
        "testFramework": "Pest 3.8 / PHPUnit 11",
        "testCommand": "vendor/bin/pest",
        "altTestCommand": "vendor/bin/phpunit",
        "buildCommand": "N/A",
        "testDbTier": "SQLite In-Memory (:memory:)",
        "configFile": "phpunit.xml",
        "notes": "Runs unit and feature test suites under tests/ directory.",
    },
    "backend-logistic-daily": {
        "domain": "DC Inbound Booking, Checkpoint Scan, PND Tonase, POD",
        "techStack": "PHP ^8.1, Laravel 10",
        "testFramework": "PHPUnit 10",
        "testCommand": "vendor/bin/phpunit",
        "altTestCommand": "php artisan test",
        "buildCommand": "N/A",
        "testDbTier": "SQLite In-Memory (:memory:)",
        "configFile": "phpunit.xml",
        "notes": "Uses phpunit.xml with in-memory SQLite.",
    },
    "backend-marketing-daily": {
        "domain": "Event Management, Canvasing Live Sync, Pluggable Approvals",
        "techStack": "PHP ^8.2, Laravel 12",
        "testFramework": "Pest 4.1 / PHPUnit 12",
        "testCommand": "vendor/bin/pest",
        "altTestCommand": "vendor/bin/phpunit",
        "buildCommand": "N/A",
        "testDbTier": "SQLite In-Memory (:memory:)",
        "configFile": "phpunit.xml",
        "notes": "Pest test runner with isolated SQLite memory connection.",
    },
    "backend-operational-daily": {
        "domain": "EOD Tender Recon, Store Targets, Barcode Labels",
        "techStack": "PHP ^8.2, Laravel 12",
        "testFramework": "PHPUnit 11",
        "testCommand": "vendor/bin/phpunit",
        "altTestCommand": "php artisan test",
        "buildCommand": "N/A",
        "testDbTier": "SQLite In-Memory (:memory:)",
        "configFile": "phpunit.xml",
        "notes": "Validates tender collection and operational store logic.",
    },
    "backend-pos-daily": {
        "domain": "High-throughput POS Kasir, Split Invoice, EDC BCA",
        "techStack": "PHP ^8.2, Laravel 12",
        "testFramework": "PHPUnit 11",
        "testCommand": "vendor/bin/phpunit",
        "altTestCommand": "php artisan test",
        "buildCommand": "N/A",
        "testDbTier": "SQLite In-Memory (:memory:)",
        "configFile": "phpunit.xml",
        "notes": "High concurrency transaction assertions on SQLite memory schema.",
    },
    "backend-wms-daily": {
        "domain": "Warehouse Management (Inbound, LP, Putaway, Count)",
        "techStack": "PHP ^8.1, Laravel 10",
        "testFramework": "PHPUnit 10",
        "testCommand": "vendor/bin/phpunit",
        "altTestCommand": "php artisan test",
        "buildCommand": "N/A",
        "testDbTier": "SQLite In-Memory (:memory:)",
        "configFile": "phpunit.xml",
        "notes": "Base test cases extend WmsTestCase using in-memory SQLite migrations.",
    },
    "vis-backend": {
        "domain": "Visitor Management System REST API",
        "techStack": "Go 1.25, Gin, GORM",
        "testFramework": "Go Testing (testing pkg)",
        "testCommand": "go test ./...",
        "altTestCommand": "go test -v ./...",
        "buildCommand": "go build -o bin/server.exe main.go",
        "testDbTier": "Mock / In-Memory DB",
        "configFile": "go.mod",
        "notes": "Native Go test suite covering HTTP handlers and auth logic.",
    },
    "vis-frontend": {
        "domain": "Visitor Management System UI",
        "techStack": "React 19, Vite, Tailwind v4, Shadcn",
        "testFramework": "[NO_TEST_RUNNER]",
        "testCommand": "[NO_TEST_RUNNER]",
        "altTestCommand": "N/A",
        "buildCommand": "npm run build",
        "testDbTier": "N/A",
        "configFile": "package.json",
        "notes": "No automated unit tests configured. Build assertion: npm run build.",
    },
    "web-daily": {
        "domain": "Unified Multi-Domain Frontend SPA",
        "techStack": "React 18, Vite 4, AntD 5, TanStack Query 5",
        "testFramework": "Node.js Test Runner (node:test)",
        "testCommand": "npm test",
        "altTestCommand": "npm run test:file -- <path>",
        "buildCommand": '$env:NODE_OPTIONS="--max-old-space-size=4096"; npm run build',
        "testDbTier": "N/A (Pure Model / Logic Unit Tests)",
        "configFile": "package.json",
        "notes": "Use single-file node:test for fast unit verification. Full production build requires 4GB heap limit.",
    },
    "rkm_member": {
        "domain": "RKM Mobile Customer Loyalty API",
        "techStack": "PHP ^8.1, Laravel 10",
        "testFramework": "PHPUnit 10",
        "testCommand": "vendor/bin/phpunit",
        "altTestCommand": "php artisan test",
        "buildCommand": "N/A",
        "testDbTier": "SQLite In-Memory (:memory:)",
        "configFile": "phpunit.xml",
        "notes": "Legacy consumer loyalty API.",
    },
    "member-triwarna-fix": {
        "domain": "Triwarna Mobile Member Loyalty Backend",
        "techStack": "PHP ^7.3|^8.0, Laravel 8",
        "testFramework": "PHPUnit 9",
        "testCommand": "vendor/bin/phpunit",
        "altTestCommand": "php artisan test",
        "buildCommand": "N/A",
        "testDbTier": "SQLite In-Memory (:memory:)",
        "configFile": "phpunit.xml",
        "notes": "Legacy Laravel 8 member system.",
    },
}

# Built-in Official & Verified Adapters (ADR-036 & ADR-037)
BUILTIN_ADAPTERS: list[dict[str, Any]] = [
    {
        "adapter_id": "laragon-php83-phpunit-adapter",
        "name": "Laragon PHP 8.3 PHPUnit / Pest / Artisan Test Adapter",
        "version": "1.0.0",
        "trust_tier": "OFFICIAL",
        "supported_resource_types": ["REPOSITORY", "TEST_CONFIG"],
        "capabilities": ["test.execute", "test.filter", "sqlite.in_memory_guard"],
        "binary_resolved": "C:/laragon/bin/php/php-8.3.30-Win32-vs16-x64/php.exe",
        "risk_level": "CONTROLLED",
        "description": "Executes Laravel PHPUnit/Pest suites using Laragon PHP 8.3.30 (with pdo_sqlite) forced to SQLite :memory:.",
    },
    {
        "adapter_id": "go-native-test-adapter",
        "name": "Go 1.25 Native Test & Build Adapter",
        "version": "1.0.0",
        "trust_tier": "OFFICIAL",
        "supported_resource_types": ["REPOSITORY", "TEST_CONFIG"],
        "capabilities": ["test.execute", "build.verify"],
        "binary_resolved": "C:/Program Files/Go/bin/go.exe",
        "risk_level": "CONTROLLED",
        "description": "Runs native `go test ./...` for Go microservices (vis-backend).",
    },
    {
        "adapter_id": "node-test-runner-adapter",
        "name": "Node.js 22 Native Test Runner Adapter",
        "version": "1.0.0",
        "trust_tier": "OFFICIAL",
        "supported_resource_types": ["REPOSITORY", "TEST_CONFIG"],
        "capabilities": ["test.execute", "test.single_file"],
        "binary_resolved": "C:/Program Files/nodejs/node.EXE",
        "risk_level": "CONTROLLED",
        "description": "Executes `node --test` unit tests for React/TypeScript frontend models (web-daily).",
    },
    {
        "adapter_id": "local-sandbox-test-registry-adapter",
        "name": "Anyar Group Test Runner Registry Bridge",
        "version": "1.2.0",
        "trust_tier": "VERIFIED",
        "supported_resource_types": ["TEST_CONFIG", "REPOSITORY"],
        "capabilities": ["registry.discover", "config.verify_disk"],
        "binary_resolved": str(TEST_REGISTRY_SCRIPT),
        "risk_level": "READ_ONLY",
        "description": "Bridges `local-sandbox/scripts/test-runner-registry.cjs` into the Cockpit Resource Registry.",
    },
    {
        "adapter_id": "sql-portability-static-linter-adapter",
        "name": "SQL Portability Static Linter (SQL-01..SQL-05)",
        "version": "1.1.0",
        "trust_tier": "VERIFIED",
        "supported_resource_types": ["REPOSITORY", "DATABASE"],
        "capabilities": ["lint.sql_portability", "static.analysis"],
        "binary_resolved": str(SQL_LINTER_SCRIPT),
        "risk_level": "READ_ONLY",
        "description": "Wraps `local-sandbox/scripts/check-sql-portability.cjs` to detect SQL Server constructs incompatible with SQLite/MySQL.",
    },
]


def _load_test_history() -> list[dict[str, Any]]:
    with _HISTORY_FILE_LOCK:
        if not TEST_HISTORY_FILE.exists():
            return []
        try:
            data = json.loads(TEST_HISTORY_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def _save_test_history(runs: list[dict[str, Any]]) -> None:
    with _HISTORY_FILE_LOCK:
        TEST_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(runs[:100], indent=2)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(TEST_HISTORY_FILE.parent),
            prefix=".test_hist_",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp.write(payload)
            tmp_path = Path(tmp.name)
        os.replace(str(tmp_path), str(TEST_HISTORY_FILE))


def _resolve_repo_resources_and_dir(
    db: Session,
    repo_name: str,
    workspace_id: str | None = None,
) -> tuple[Resource | None, Resource | None, Path]:
    """
    Phase C0.A / C1: Resolve Repository/TestConfig resources and physical directory
    from DB identity first, enforcing active workspace scope when provided.
    """
    repo_res = (
        db.query(Resource)
        .filter(Resource.resource_type == "REPOSITORY", Resource.canonical_name == repo_name)
        .first()
    )
    test_res = (
        db.query(Resource)
        .filter(Resource.resource_type == "TEST_CONFIG", Resource.canonical_name == f"{repo_name}-tests")
        .first()
    )
    if workspace_id is not None:
        ws_rids = resolve_workspace_resource_ids(db, workspace_id)
        in_ws = (repo_res is not None and repo_res.id in ws_rids) or (
            test_res is not None and test_res.id in ws_rids
        )
        if not in_ws:
            raise ValueError(f"Repository '{repo_name}' is not associated with the active workspace")

    if repo_res and repo_res.physical_path:
        repo_dir = Path(repo_res.physical_path)
    elif test_res and test_res.physical_path:
        repo_dir = Path(test_res.physical_path)
    elif workspace_id is None:
        repo_dir = WORKSPACE_ROOT / repo_name
    else:
        raise ValueError(f"Repository '{repo_name}' has no registered physical_path")
    return repo_res, test_res, repo_dir


def list_test_run_history(
    repo_name: str | None = None,
    limit: int = 40,
    workspace_id: str | None = None,
    db: Session | None = None,
) -> list[dict[str, Any]]:
    """ADR-030 & Phase C1: Return persisted test execution history optionally scoped by workspace."""
    runs = _load_test_history()
    if workspace_id is not None:
        ws_rids = resolve_workspace_resource_ids(db, workspace_id) if db is not None else set()
        runs = [
            r
            for r in runs
            if r.get("workspace_id") == workspace_id
            or (r.get("workspace_id") is None and bool(ws_rids) and r.get("resource_id") in ws_rids)
        ]
    if repo_name:
        runs = [r for r in runs if r.get("repo_name") == repo_name]
    return runs[:limit]


def get_test_runner_registry(db: Session, workspace_id: str | None = None) -> list[dict[str, Any]]:
    """
    ADR-030 & Phase C1: Load canonical test/build runners, resolve physical paths from
    registered resources (avoiding hardcoded WORKSPACE_ROOT), and filter by workspace_id when set.
    """
    ws_rids = resolve_workspace_resource_ids(db, workspace_id) if workspace_id is not None else None
    ws_map = get_resource_workspace_map(db)
    history = list_test_run_history(limit=100, workspace_id=workspace_id, db=db)
    latest_by_repo: dict[str, dict[str, Any]] = {}
    for run in history:
        rn = run.get("repo_name")
        if rn and rn not in latest_by_repo:
            latest_by_repo[rn] = run

    resources = db.query(Resource).all()
    repo_res_map = {r.canonical_name: r for r in resources if r.resource_type == "REPOSITORY"}
    test_cfg_map = {
        (r.metadata_json or {}).get("target_repo", r.canonical_name.removesuffix("-tests")): r
        for r in resources
        if r.resource_type == "TEST_CONFIG"
    }

    toolchains = detect_toolchains()
    preferred_php = toolchains["php"]["preferred_binary"]

    enriched: list[dict[str, Any]] = []
    for repo_key, spec in CANONICAL_TEST_REGISTRY.items():
        repo_res = repo_res_map.get(repo_key)
        test_res = test_cfg_map.get(repo_key)

        if workspace_id is not None:
            in_ws = (repo_res is not None and repo_res.id in (ws_rids or set())) or (
                test_res is not None and test_res.id in (ws_rids or set())
            )
            if not in_ws:
                continue

        if repo_res and repo_res.physical_path:
            repo_dir = Path(repo_res.physical_path)
            path_source = "RESOURCE_PHYSICAL_PATH"
        elif test_res and test_res.physical_path:
            repo_dir = Path(test_res.physical_path)
            path_source = "TEST_CONFIG_PHYSICAL_PATH"
        else:
            repo_dir = WORKSPACE_ROOT / repo_key
            path_source = "CANONICAL_FALLBACK"

        config_path = repo_dir / spec["configFile"]
        tests_dir = repo_dir / "tests"
        available_test_files: list[str] = []
        if tests_dir.is_dir():
            for tf in sorted(tests_dir.rglob("*Test.php"))[:15]:
                try:
                    available_test_files.append(str(tf.relative_to(repo_dir)).replace("\\", "/"))
                except ValueError:
                    pass
        elif repo_key == "web-daily" and (repo_dir / "src").is_dir():
            for tf in sorted((repo_dir / "src").rglob("*.test.*"))[:15]:
                try:
                    available_test_files.append(str(tf.relative_to(repo_dir)).replace("\\", "/"))
                except ValueError:
                    pass

        last_run = latest_by_repo.get(repo_key)
        freshness = (
            evaluate_test_evidence_freshness(
                last_run,
                capture_git_evidence_fingerprint(repo_dir) if (repo_dir / ".git").exists() else None,
            )
            if last_run
            else {"status": "UNKNOWN", "reason": "No test execution recorded"}
        )
        owner_ws_ids = (
            ws_map.get(repo_res.id, [])
            if repo_res
            else (ws_map.get(test_res.id, []) if test_res else [])
        )

        enriched.append(
            {
                "repo_name": repo_key,
                "repository_resource_id": repo_res.id if repo_res else None,
                "test_config_resource_id": test_res.id if test_res else None,
                "registry_status": repo_res.registry_status if repo_res else "UNREGISTERED",
                "workspace_ids": owner_ws_ids,
                "physical_path": str(repo_dir),
                "path_source": path_source,
                "domain": spec["domain"],
                "tech_stack": spec["techStack"],
                "test_framework": spec["testFramework"],
                "official_test_command": spec["testCommand"],
                "alt_test_command": spec["altTestCommand"],
                "build_command": spec["buildCommand"],
                "test_db_tier": spec["testDbTier"],
                "config_file": spec["configFile"],
                "config_verified_on_disk": config_path.is_file(),
                "resolved_toolchain": (
                    preferred_php
                    if "PHP" in spec["techStack"]
                    else (
                        toolchains["go"]["binary"]
                        if "Go" in spec["techStack"]
                        else toolchains["node"]["binary"]
                    )
                ),
                "available_test_files": available_test_files,
                "notes": spec["notes"],
                "last_run": last_run,
                "evidence_freshness": freshness,
            }
        )
    return enriched


def _parse_test_counts(output: str, returncode: int) -> dict[str, int]:
    """Parse pass/fail/assertion counts from PHPUnit, Pest, Go test, or Node test output."""
    passed = 0
    failed = 0
    assertions = 0

    # PHPUnit classic: "OK (5 tests, 12 assertions)"
    m_ok = re.search(r"OK\s*\((\d+)\s+tests?,\s*(\d+)\s+assertions?\)", output)
    if m_ok:
        passed = int(m_ok.group(1))
        assertions = int(m_ok.group(2))
        return {"passed": passed, "failed": 0, "assertions": assertions}

    # PHPUnit failures: "Tests: 5, Assertions: 10, Failures: 1" or "Errors: 1"
    m_fail = re.search(r"Tests:\s*(\d+),\s*Assertions:\s*(\d+)", output)
    if m_fail:
        total = int(m_fail.group(1))
        assertions = int(m_fail.group(2))
        f_match = re.search(r"Failures:\s*(\d+)", output)
        e_match = re.search(r"Errors:\s*(\d+)", output)
        failed = (int(f_match.group(1)) if f_match else 0) + (int(e_match.group(1)) if e_match else 0)
        passed = max(0, total - failed)
        return {"passed": passed, "failed": failed, "assertions": assertions}

    # Pest / Artisan test: "Tests:    2 passed (5 assertions)" or "1 failed, 2 passed"
    m_pest_pass = re.search(r"(\d+)\s+passed", output)
    m_pest_fail = re.search(r"(\d+)\s+failed", output)
    m_pest_assert = re.search(r"\((\d+)\s+assertions?\)", output)
    if m_pest_pass or m_pest_fail:
        passed = int(m_pest_pass.group(1)) if m_pest_pass else 0
        failed = int(m_pest_fail.group(1)) if m_pest_fail else 0
        assertions = int(m_pest_assert.group(1)) if m_pest_assert else passed
        return {"passed": passed, "failed": failed, "assertions": assertions}

    # Node test runner: "# pass 4" / "# fail 0" or "ℹ pass 4"
    m_node_pass = re.search(r"(?:#|ℹ)\s*pass\s+(\d+)", output)
    m_node_fail = re.search(r"(?:#|ℹ)\s*fail\s+(\d+)", output)
    if m_node_pass or m_node_fail:
        passed = int(m_node_pass.group(1)) if m_node_pass else 0
        failed = int(m_node_fail.group(1)) if m_node_fail else 0
        return {"passed": passed, "failed": failed, "assertions": passed + failed}

    # Go test: count "ok  \t" and "FAIL\t"
    go_ok = len(re.findall(r"^ok\s+\S+", output, flags=re.MULTILINE))
    go_fail = len(re.findall(r"^FAIL\s+\S+", output, flags=re.MULTILINE))
    if go_ok or go_fail:
        return {"passed": go_ok, "failed": go_fail, "assertions": go_ok + go_fail}

    return {"passed": 1 if returncode == 0 else 0, "failed": 0 if returncode == 0 else 1, "assertions": 0}


def _validate_test_filter(test_filter: str | None) -> str | None:
    """Validate optional test filter string to block CLI flag or shell injection."""
    if test_filter is None:
        return None
    cleaned = test_filter.strip()
    if not cleaned:
        return None
    if len(cleaned) > 120:
        raise ValueError("test_filter exceeds 120-character limit")
    if cleaned.startswith("-") or not _TEST_FILTER_RE.match(cleaned):
        raise ValueError("Invalid test_filter format; only safe identifier patterns are allowed")
    return cleaned


def _validate_test_file(test_file: str | None, repo_dir: Path, spec: dict[str, str]) -> str | None:
    """Validate optional test_file path stays strictly inside repo_dir with an allowed extension."""
    if test_file is None:
        return None
    cleaned = test_file.strip().replace("\\", "/")
    if not cleaned:
        return None
    if "\x00" in cleaned or cleaned.startswith("-"):
        raise ValueError("Invalid test_file value")
    rel = Path(cleaned)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("test_file cannot traverse outside repository root")

    resolved_root = repo_dir.resolve()
    resolved_target = (resolved_root / rel).resolve()
    try:
        resolved_target.relative_to(resolved_root)
    except ValueError:
        raise ValueError("test_file resolves outside repository root")

    tech = spec.get("techStack", "")
    name_lower = rel.name.lower()
    if "PHP" in tech and not name_lower.endswith(".php"):
        raise ValueError("PHP test_file must reference a .php test file")
    if "Go" in tech and not name_lower.endswith("_test.go"):
        raise ValueError("Go test_file must reference a *_test.go file")
    if "React" in tech and not any(
        name_lower.endswith(ext)
        for ext in (".test.js", ".test.mjs", ".test.cjs", ".test.ts", ".test.tsx", ".test.jsx")
    ):
        raise ValueError("Node test_file must reference a *.test.* file")

    return str(rel).replace("\\", "/")


def _terminate_process_tree(proc: subprocess.Popen[str] | None) -> None:
    """Kill process tree on Windows/POSIX and wait until child handles exit."""
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=5,
                check=False,
                creationflags=creation_flags,
            )
        except Exception:
            pass
    if proc.poll() is None:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def _run_bounded_subprocess(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
    timeout_sec: float,
    run_id: str,
    repo_name: str,
    preflight_run_id: str | None = None,
) -> tuple[int, str, int, str]:
    """
    Execute a single allowlisted command with shell=False, bounded output capture,
    cooperative cancel verification, and deterministic process-tree cleanup.
    Returns (exit_code, raw_output, duration_ms, terminal_status_hint).
    """
    global _ACTIVE_PROC
    t0 = time.perf_counter()
    deadline = t0 + max(0.5, timeout_sec)
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    if os.name == "nt":
        creation_flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)

    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        creationflags=creation_flags,
    )

    chunks: list[str] = []
    char_count = 0

    def _drain_output() -> None:
        nonlocal char_count
        if not proc.stdout:
            return
        try:
            while True:
                piece = proc.stdout.read(2048)
                if not piece:
                    break
                if char_count < MAX_RAW_OUTPUT_CHARS:
                    remaining = MAX_RAW_OUTPUT_CHARS - char_count
                    chunks.append(piece[:remaining])
                    char_count += min(len(piece), remaining)
        except Exception:
            pass

    reader = threading.Thread(target=_drain_output, daemon=True)
    reader.start()

    with _ACTIVE_STATE_LOCK:
        _ACTIVE_PROC = proc
        _ACTIVE_RUNNER_STATE.update(
            {
                "state": "RUNNING",
                "running": True,
                "run_id": run_id,
                "preflight_run_id": preflight_run_id,
                "repo_name": repo_name,
                "pid": proc.pid,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "cancel_requested": False,
            }
        )

    terminal_hint = "COMPLETED"
    try:
        while proc.poll() is None:
            with _ACTIVE_STATE_LOCK:
                cancel_req = bool(_ACTIVE_RUNNER_STATE.get("cancel_requested"))
            if cancel_req:
                terminal_hint = "CANCELLED"
                _terminate_process_tree(proc)
                break
            if time.perf_counter() >= deadline:
                terminal_hint = "TIMED_OUT"
                _terminate_process_tree(proc)
                break
            time.sleep(0.15)

        if proc.poll() is None:
            _terminate_process_tree(proc)
        reader.join(timeout=2.0)
        rc = proc.returncode if proc.returncode is not None else (130 if terminal_hint == "CANCELLED" else 124)
        duration_ms = int((time.perf_counter() - t0) * 1000)
        raw_out = "".join(chunks)
        if terminal_hint == "TIMED_OUT":
            raw_out = f"Execution timed out after {int(timeout_sec)}s.\n{raw_out}"
        elif terminal_hint == "CANCELLED":
            raw_out = f"Execution cancelled by user (process tree terminated).\n{raw_out}"
        return rc, raw_out, duration_ms, terminal_hint
    finally:
        with _ACTIVE_STATE_LOCK:
            _ACTIVE_PROC = None
            _ACTIVE_RUNNER_STATE.update(
                {
                    "state": "IDLE",
                    "running": False,
                    "run_id": None,
                    "preflight_run_id": None,
                    "repo_name": None,
                    "pid": None,
                    "started_at": None,
                    "cancel_requested": False,
                }
            )


def cancel_active_runner(db: Session, workspace_id: str | None = None) -> dict[str, Any]:
    """
    Phase C0.B: Cancel an active Quality/Pre-Flight runner, terminate its process tree,
    and verify termination before returning.
    """
    gate = execute_controlled_action(
        db=db,
        action_name="quality.preflight_cancel",
        workspace_id=workspace_id,
        params={},
        record_historical_event=False,
    )
    with _ACTIVE_STATE_LOCK:
        is_running = bool(_ACTIVE_RUNNER_STATE.get("running"))
        active_run_id = _ACTIVE_RUNNER_STATE.get("run_id")
        active_repo = _ACTIVE_RUNNER_STATE.get("repo_name")
        active_pid = _ACTIVE_RUNNER_STATE.get("pid")
        proc = _ACTIVE_PROC
        if is_running:
            _ACTIVE_RUNNER_STATE["cancel_requested"] = True
            _ACTIVE_RUNNER_STATE["state"] = "CANCELLING"

    if not is_running:
        return {"status": "NO_ACTIVE_RUNNER", "audit_id": gate.get("audit_id")}

    _terminate_process_tree(proc)
    # Wait up to 3s for runner thread cleanup to clear RUNNING -> IDLE
    wait_until = time.perf_counter() + 3.0
    while time.perf_counter() < wait_until:
        with _ACTIVE_STATE_LOCK:
            if not _ACTIVE_RUNNER_STATE.get("running"):
                break
        time.sleep(0.05)

    return {
        "status": "CANCELLED",
        "run_id": active_run_id,
        "repo_name": active_repo,
        "pid": active_pid,
        "audit_id": gate.get("audit_id"),
    }


def _update_audit_outcome(db: Session, audit_id: str | None, execution_status: str, summary: str, duration_ms: int) -> None:
    if not audit_id:
        return
    row = db.query(AuditLog).filter(AuditLog.id == audit_id).first()
    if row:
        row.execution_status = execution_status
        row.outcome_summary = summary[:500]
        row.duration_ms = max(0, int(duration_ms))


def _execute_repository_tests_locked(
    db: Session,
    repo_name: str,
    test_filter: str | None = None,
    test_file: str | None = None,
    workspace_id: str | None = None,
    preflight_run_id: str | None = None,
    source_trigger: str = "MANUAL_QUALITY",
    timeout_sec: float = UNIT_TEST_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Execute one repository test runner assuming _RUNNER_EXEC_LOCK is already held."""
    if repo_name not in CANONICAL_TEST_REGISTRY:
        raise ValueError(f"Repository '{repo_name}' is not in the canonical test runner registry")

    spec = CANONICAL_TEST_REGISTRY[repo_name]
    repo_res, test_res, repo_dir = _resolve_repo_resources_and_dir(
        db, repo_name, workspace_id=workspace_id
    )
    if not repo_dir.is_dir():
        raise ValueError(f"Repository directory not found on disk: {repo_dir}")

    if spec["testCommand"] == "[NO_TEST_RUNNER]":
        raise ValueError(f"Repository '{repo_name}' has no automated unit test runner configured (Build-only)")

    clean_filter = _validate_test_filter(test_filter)
    clean_file = _validate_test_file(test_file, repo_dir, spec)

    toolchains = detect_toolchains()
    preferred_php = toolchains["php"]["preferred_binary"]
    go_bin = toolchains["go"]["binary"] or "go"
    node_bin = toolchains["node"]["binary"] or "node"
    target_res_id = (test_res.id if test_res else None) or (repo_res.id if repo_res else None)

    env = os.environ.copy()
    php_dir = str(Path(preferred_php).parent)
    env["PATH"] = f"{php_dir};{env.get('PATH', '')}"
    env["APP_ENV"] = "testing"
    env["DB_CONNECTION"] = "sqlite"
    env["DB_DATABASE"] = ":memory:"
    env["CACHE_DRIVER"] = "array"
    env["SESSION_DRIVER"] = "array"
    env["QUEUE_CONNECTION"] = "sync"

    cmd: list[str] = []
    toolchain_used = preferred_php

    if "PHP" in spec["techStack"]:
        phpunit_bin = repo_dir / "vendor" / "phpunit" / "phpunit" / "phpunit"
        pest_bin = repo_dir / "vendor" / "pestphp" / "pest" / "bin" / "pest"
        if "Pest" in spec["testFramework"] and pest_bin.is_file():
            cmd = [preferred_php, str(pest_bin), "--colors=never"]
        elif phpunit_bin.is_file():
            cmd = [preferred_php, str(phpunit_bin), "--colors=never"]
        else:
            cmd = [preferred_php, "artisan", "test", "--without-tty"]

        if clean_file:
            cmd.append(clean_file)
        if clean_filter:
            cmd.extend(["--filter", clean_filter])

    elif "Go" in spec["techStack"]:
        toolchain_used = go_bin
        cmd = [go_bin, "test", "./..."]
        if clean_filter:
            cmd.extend(["-run", clean_filter])

    elif repo_name == "web-daily":
        toolchain_used = node_bin
        target_tf = clean_file
        if not target_tf:
            candidates = list((repo_dir / "src").rglob("*.test.*")) if (repo_dir / "src").is_dir() else []
            if candidates:
                target_tf = str(candidates[0].relative_to(repo_dir)).replace("\\", "/")
        if target_tf:
            cmd = [node_bin, "--test", target_tf]
        else:
            cmd = [toolchains["npm"]["binary"] or "npm.cmd", "test"]

    git_ev = capture_git_evidence_fingerprint(repo_dir)
    gate = execute_controlled_action(
        db=db,
        action_name="test.run",
        workspace_id=workspace_id,
        resource_id=target_res_id,
        params={
            "repo_name": repo_name,
            "toolchain": toolchain_used,
            "test_filter": clean_filter,
            "test_file": clean_file,
            "preflight_run_id": preflight_run_id,
        },
        record_historical_event=False,
    )

    run_id = str(uuid.uuid4())
    rc, raw_out, duration_ms, terminal_hint = _run_bounded_subprocess(
        cmd=cmd,
        cwd=repo_dir,
        env=env,
        timeout_sec=timeout_sec,
        run_id=run_id,
        repo_name=repo_name,
        preflight_run_id=preflight_run_id,
    )

    counts = _parse_test_counts(raw_out, rc)
    if terminal_hint == "CANCELLED":
        status = "CANCELLED"
    elif terminal_hint == "TIMED_OUT":
        status = "TIMED_OUT"
    else:
        status = "PASSED" if rc == 0 and counts["failed"] == 0 else "FAILED"

    history = _load_test_history()
    prev_run = next((r for r in history if r.get("repo_name") == repo_name), None)
    if status in ("CANCELLED", "TIMED_OUT"):
        regression_status = status
        regression_detected = False
    elif not prev_run:
        regression_status = "BASELINE_PASS" if status == "PASSED" else "BASELINE_FAIL"
        regression_detected = False
    else:
        if prev_run.get("status") == "PASSED" and status == "FAILED":
            regression_status = "REGRESSION"
            regression_detected = True
        elif prev_run.get("status") == "FAILED" and status == "PASSED":
            regression_status = "FIXED"
            regression_detected = False
        elif status == "FAILED" and counts["failed"] > prev_run.get("failed_count", 0):
            regression_status = "REGRESSION"
            regression_detected = True
        else:
            regression_status = "STABLE_PASS" if status == "PASSED" else "STABLE_FAIL"
            regression_detected = False

    clean_excerpt = str(sanitize_payload(raw_out.strip()))[-3500:]
    run_record = {
        "run_id": run_id,
        "workspace_id": workspace_id,
        "preflight_run_id": preflight_run_id,
        "source_trigger": source_trigger,
        "repo_name": repo_name,
        "resource_id": target_res_id,
        "framework": spec["testFramework"],
        "command_executed": " ".join(cmd),
        "toolchain_binary": toolchain_used,
        "test_db_tier": spec["testDbTier"],
        "test_filter": clean_filter,
        "test_file": clean_file,
        "status": status,
        "exit_code": rc,
        "passed_count": counts["passed"],
        "failed_count": counts["failed"],
        "assertions_count": counts["assertions"],
        "duration_ms": duration_ms,
        "regression_status": regression_status,
        "regression_detected": regression_detected,
        "git_branch": git_ev.get("branch"),
        "git_head_sha": git_ev.get("head_sha"),
        "git_is_dirty": git_ev.get("is_dirty"),
        "working_tree_fingerprint": git_ev.get("working_tree_fingerprint"),
        "output_excerpt": clean_excerpt,
        "audit_id": gate.get("audit_id"),
        "executed_at": datetime.now(timezone.utc).isoformat(),
    }

    history.insert(0, run_record)
    _save_test_history(history)

    now = datetime.now(timezone.utc)
    if test_res:
        st = db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id == test_res.id).first()
        if st:
            st.health_status = "HEALTHY" if status == "PASSED" else "WARNING"
            summary = dict(st.state_summary or {})
            summary["last_run_status"] = status
            summary["passed_count"] = counts["passed"]
            summary["failed_count"] = counts["failed"]
            summary["duration_ms"] = duration_ms
            summary["regression_status"] = regression_status
            summary["last_executed_at"] = run_record["executed_at"]
            summary["git_head_sha"] = git_ev.get("head_sha")
            st.state_summary = summary
            st.last_checked_at = now
            st.last_reconciled_at = now

    _update_audit_outcome(
        db=db,
        audit_id=gate.get("audit_id"),
        execution_status="SUCCEEDED" if status == "PASSED" else "FAILED",
        summary=f"Executed test.run for '{repo_name}' -> {status} ({counts['passed']}P/{counts['failed']}F)",
        duration_ms=duration_ms,
    )

    db.add(
        HistoricalEvent(
            resource_id=target_res_id,
            workspace_id=workspace_id,
            event_type="TEST_SUITE_EXECUTED",
            severity="INFO" if status == "PASSED" else "WARNING",
            summary=(
                f"[{status}] {repo_name} ({spec['testFramework']}): "
                f"{counts['passed']} passed, {counts['failed']} failed in {duration_ms}ms ({regression_status})"
            ),
            payload={
                "run_id": run_id,
                "preflight_run_id": preflight_run_id,
                "repo_name": repo_name,
                "status": status,
                "passed": counts["passed"],
                "failed": counts["failed"],
                "duration_ms": duration_ms,
                "regression_status": regression_status,
                "audit_id": gate.get("audit_id"),
            },
            occurred_at=now,
        )
    )
    db.commit()
    return run_record


def execute_repository_tests(
    db: Session,
    repo_name: str,
    test_filter: str | None = None,
    test_file: str | None = None,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """Execute one repository test runner protected by sequential _RUNNER_EXEC_LOCK (HTTP 409 if busy)."""
    if not _RUNNER_EXEC_LOCK.acquire(blocking=False):
        raise RunnerBusyError("Another Quality or Pre-Flight runner is already in progress")
    try:
        return _execute_repository_tests_locked(
            db=db,
            repo_name=repo_name,
            test_filter=test_filter,
            test_file=test_file,
            workspace_id=workspace_id,
            source_trigger="MANUAL_QUALITY",
        )
    finally:
        _RUNNER_EXEC_LOCK.release()


def _run_sql_portability_linter_locked(
    db: Session,
    repo_name: str | None = None,
    workspace_id: str | None = None,
    preflight_run_id: str | None = None,
    timeout_sec: float = SQL_LINTER_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Run SQL portability linter assuming _RUNNER_EXEC_LOCK is already held."""
    if workspace_id is not None and repo_name and repo_name != "ALL":
        _resolve_repo_resources_and_dir(db, repo_name, workspace_id=workspace_id)

    toolchains = detect_toolchains()
    node_bin = toolchains["node"]["binary"] or "node"
    cmd = [node_bin, str(SQL_LINTER_SCRIPT)]
    if repo_name and repo_name != "ALL":
        cmd.append(f"--repo={repo_name}")

    rc, out, duration_ms, terminal_hint = _run_bounded_subprocess(
        cmd=cmd,
        cwd=WORKSPACE_ROOT,
        env=os.environ.copy(),
        timeout_sec=timeout_sec,
        run_id=str(uuid.uuid4()),
        repo_name=f"sql-linter:{repo_name or 'ALL'}",
        preflight_run_id=preflight_run_id,
    )

    violations: list[dict[str, Any]] = []
    pattern = re.compile(
        r"\[(SQL-0[1-5])\]\s+([^\n:]+):(\d+)\s*\n\s*Snippet:\s*([^\n]+)\s*\n\s*Issue:\s*([^\n]+)",
        re.MULTILINE,
    )
    for m in pattern.finditer(out):
        violations.append(
            {
                "rule": m.group(1),
                "file": m.group(2).strip(),
                "line": int(m.group(3)),
                "snippet": m.group(4).strip(),
                "issue": m.group(5).strip(),
            }
        )

    def _extract_int(label: str) -> int:
        m = re.search(rf"{label}\s*:\s*(\d+)", out)
        return int(m.group(1)) if m else 0

    rule_summary = {
        "SQL-01": _extract_int(r"\[SQL-01\] COLLATE DATABASE_DEFAULT"),
        "SQL-02": _extract_int(r"\[SQL-02\] STRING_AGG"),
        "SQL-03": _extract_int(r"\[SQL-03\] Raw String Concat \(\+\)"),
        "SQL-04": _extract_int(r"\[SQL-04\] Direct EXEC Calls"),
        "SQL-05": _extract_int(r"\[SQL-05\] Cross-Database Dot Notation"),
    }

    if terminal_hint in ("CANCELLED", "TIMED_OUT"):
        linter_status = terminal_hint
    else:
        linter_status = "CLEAN" if len(violations) == 0 and rc == 0 else "VIOLATIONS_FOUND"

    return {
        "scope": repo_name or "ALL_8_LARAVEL_BACKENDS",
        "backends_scanned": _extract_int("Backends Scanned"),
        "files_scanned": _extract_int("Total Files Scanned"),
        "total_violations": len(violations),
        "status": linter_status,
        "exit_code": rc,
        "duration_ms": duration_ms,
        "rule_summary": rule_summary,
        "violations": violations[:150],
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def run_sql_portability_linter(
    db: Session,
    repo_name: str | None = None,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """ADR-030 & Phase C0.B: Execute SQL portability linter under sequential runner lock."""
    if not _RUNNER_EXEC_LOCK.acquire(blocking=False):
        raise RunnerBusyError("Another Quality or Pre-Flight runner is already in progress")
    try:
        return _run_sql_portability_linter_locked(db, repo_name=repo_name, workspace_id=workspace_id)
    finally:
        _RUNNER_EXEC_LOCK.release()


def preview_preflight_targets(
    db: Session,
    repo_name: str,
    include_impacted: bool = False,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """
    Phase C0.D1: Preview eligible Pre-Flight execution targets (default 1 repo, or opt-in
    max 3 repos with Impact Graph recommendations) without executing any runner.
    """
    if repo_name not in CANONICAL_TEST_REGISTRY:
        raise ValueError(f"Repository '{repo_name}' is not in the canonical test runner registry")

    repo_res, _, _ = _resolve_repo_resources_and_dir(db, repo_name, workspace_id=workspace_id)
    if repo_res is None:
        raise ValueError(f"Repository '{repo_name}' is not registered in Cockpit")
    if repo_res.registry_status != "REGISTERED":
        raise ValueError(f"Repository '{repo_name}' must be REGISTERED before Pre-Flight (current: {repo_res.registry_status})")

    spec = CANONICAL_TEST_REGISTRY[repo_name]
    if spec["testCommand"] == "[NO_TEST_RUNNER]":
        raise ValueError(f"Repository '{repo_name}' has no automated unit test runner configured")

    eligible_targets: list[dict[str, Any]] = [
        {
            "repo_name": repo_name,
            "resource_id": repo_res.id,
            "role": "PRIMARY",
            "test_framework": spec["testFramework"],
            "sql_linter_eligible": repo_name.startswith("backend-") and "PHP" in spec.get("techStack", ""),
        }
    ]
    skipped_candidates: list[dict[str, str]] = []

    if include_impacted:
        ws_rids = resolve_workspace_resource_ids(db, workspace_id) if workspace_id else None
        imp = analyze_resource_impact(db, repo_res.id)
        candidate_nodes = (imp.get("blast_radius") or []) + (imp.get("direct_outgoing") or [])
        seen_names = {repo_name}
        all_repos = {
            r.id: r
            for r in db.query(Resource).filter(Resource.resource_type == "REPOSITORY").all()
        }

        for node in candidate_nodes:
            if node.get("resource_type") != "REPOSITORY":
                continue
            cname = node.get("canonical_name")
            nid = node.get("id")
            if not cname or cname in seen_names:
                continue
            seen_names.add(cname)

            cand_res = all_repos.get(nid)
            if workspace_id and nid not in (ws_rids or set()):
                skipped_candidates.append({"repo_name": cname, "reason": "OUT_OF_WORKSPACE_SCOPE"})
                continue
            if not cand_res or cand_res.registry_status != "REGISTERED":
                skipped_candidates.append({"repo_name": cname, "reason": "NOT_REGISTERED"})
                continue
            c_spec = CANONICAL_TEST_REGISTRY.get(cname)
            if not c_spec or c_spec.get("testCommand") == "[NO_TEST_RUNNER]":
                skipped_candidates.append({"repo_name": cname, "reason": "NO_TEST_RUNNER"})
                continue
            if len(eligible_targets) >= MAX_PREFLIGHT_BATCH_REPOS:
                skipped_candidates.append({"repo_name": cname, "reason": "BATCH_CAP_REACHED_MAX_3"})
                continue

            eligible_targets.append(
                {
                    "repo_name": cname,
                    "resource_id": cand_res.id,
                    "role": "IMPACTED",
                    "test_framework": c_spec["testFramework"],
                    "sql_linter_eligible": cname.startswith("backend-") and "PHP" in c_spec.get("techStack", ""),
                }
            )

    return {
        "primary_repo": repo_name,
        "workspace_id": workspace_id,
        "include_impacted": include_impacted,
        "stop_on_fail": True,
        "max_batch_repos": MAX_PREFLIGHT_BATCH_REPOS,
        "eligible_targets": eligible_targets,
        "skipped_candidates": skipped_candidates,
    }


def run_preflight_workflow(
    db: Session,
    repo_name: str,
    include_impacted: bool = False,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """
    Phase C0.B & C0.D1: Bounded sequential Pre-Flight runner (1 repo default, or opt-in
    max 3 impacted repos with stop-on-fail, 120s total batch cap, and 409 lock guard).
    """
    plan = preview_preflight_targets(
        db=db,
        repo_name=repo_name,
        include_impacted=include_impacted,
        workspace_id=workspace_id,
    )
    targets = plan["eligible_targets"]
    primary_res_id = targets[0]["resource_id"]

    if not _RUNNER_EXEC_LOCK.acquire(blocking=False):
        raise RunnerBusyError("Another Quality or Pre-Flight runner is already in progress")

    preflight_run_id = str(uuid.uuid4())
    t_batch_start = time.perf_counter()
    batch_deadline = t_batch_start + PREFLIGHT_BATCH_TIMEOUT_SEC
    gate = execute_controlled_action(
        db=db,
        action_name="quality.preflight",
        workspace_id=workspace_id,
        resource_id=primary_res_id,
        params={
            "primary_repo": repo_name,
            "include_impacted": include_impacted,
            "targets": [t["repo_name"] for t in targets],
            "preflight_run_id": preflight_run_id,
        },
        record_historical_event=False,
    )

    step_results: list[dict[str, Any]] = []
    overall_status = "PASSED"
    cancelled = False
    try:
        for tgt in targets:
            tname = tgt["repo_name"]
            remaining_batch = batch_deadline - time.perf_counter()
            if remaining_batch <= 1.0:
                overall_status = "TIMED_OUT"
                break

            linter_out: dict[str, Any] | None = None
            if tgt.get("sql_linter_eligible"):
                linter_out = _run_sql_portability_linter_locked(
                    db=db,
                    repo_name=tname,
                    workspace_id=workspace_id,
                    preflight_run_id=preflight_run_id,
                    timeout_sec=min(SQL_LINTER_TIMEOUT_SEC, remaining_batch),
                )
                if linter_out["status"] == "CANCELLED":
                    cancelled = True
                    overall_status = "CANCELLED"
                    step_results.append({"repo_name": tname, "linter": linter_out, "test_run": None})
                    break
                if linter_out["status"] == "TIMED_OUT":
                    overall_status = "TIMED_OUT"
                    step_results.append({"repo_name": tname, "linter": linter_out, "test_run": None})
                    break
                if linter_out["total_violations"] > 0:
                    overall_status = "FAILED"
                    step_results.append({"repo_name": tname, "linter": linter_out, "test_run": None})
                    break

            remaining_after_lint = batch_deadline - time.perf_counter()
            if remaining_after_lint <= 1.0:
                overall_status = "TIMED_OUT"
                step_results.append({"repo_name": tname, "linter": linter_out, "test_run": None})
                break

            test_out = _execute_repository_tests_locked(
                db=db,
                repo_name=tname,
                workspace_id=workspace_id,
                preflight_run_id=preflight_run_id,
                source_trigger="PREFLIGHT",
                timeout_sec=min(UNIT_TEST_TIMEOUT_SEC, remaining_after_lint),
            )
            step_results.append({"repo_name": tname, "linter": linter_out, "test_run": test_out})

            if test_out["status"] == "CANCELLED":
                cancelled = True
                overall_status = "CANCELLED"
                break
            if test_out["status"] != "PASSED":
                overall_status = test_out["status"]
                break

        total_duration_ms = int((time.perf_counter() - t_batch_start) * 1000)
        _update_audit_outcome(
            db=db,
            audit_id=gate.get("audit_id"),
            execution_status="SUCCEEDED" if overall_status == "PASSED" else "FAILED",
            summary=f"Pre-Flight '{repo_name}' ({len(step_results)}/{len(targets)} repos) -> {overall_status}",
            duration_ms=total_duration_ms,
        )
        db.add(
            HistoricalEvent(
                resource_id=primary_res_id,
                workspace_id=workspace_id,
                event_type="PREFLIGHT_CANCELLED" if cancelled else "PREFLIGHT_COMPLETED",
                severity="INFO" if overall_status == "PASSED" else "WARNING",
                summary=f"[{overall_status}] Pre-Flight {repo_name} ({len(step_results)}/{len(targets)} executed, {total_duration_ms}ms)",
                payload={
                    "preflight_run_id": preflight_run_id,
                    "primary_repo": repo_name,
                    "status": overall_status,
                    "targets_executed": [s["repo_name"] for s in step_results],
                    "audit_id": gate.get("audit_id"),
                },
                occurred_at=datetime.now(timezone.utc),
            )
        )
        db.commit()

        return {
            "preflight_run_id": preflight_run_id,
            "primary_repo": repo_name,
            "workspace_id": workspace_id,
            "status": overall_status,
            "stop_on_fail": True,
            "eligible_targets": targets,
            "skipped_candidates": plan["skipped_candidates"],
            "steps": step_results,
            "duration_ms": total_duration_ms,
            "audit_id": gate.get("audit_id"),
        }
    finally:
        _RUNNER_EXEC_LOCK.release()


def get_adapter_sdk_catalog() -> list[dict[str, Any]]:
    """
    ADR-036 & ADR-037: Return all Official, Verified, and Local Custom Adapters
    with their capability manifests and trust policy classification.
    """
    custom: list[dict[str, Any]] = []
    if CUSTOM_ADAPTERS_FILE.exists():
        try:
            data = json.loads(CUSTOM_ADAPTERS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                custom = data
        except Exception:
            pass
    return BUILTIN_ADAPTERS + custom


def register_custom_adapter(
    db: Session,
    adapter_id: str,
    name: str,
    supported_resource_types: list[str],
    capabilities: list[str],
    binary_resolved: str,
    description: str,
) -> dict[str, Any]:
    """
    ADR-036 & ADR-037: Register a Local Custom Adapter manifest under the `LOCAL_CUSTOM` trust tier.
    Enforces trust policy: custom adapters cannot claim `OFFICIAL` trust or `RESTRICTED` shell execution.
    """
    clean_id = re.sub(r"[^a-zA-Z0-9_-]", "-", adapter_id.strip().lower())
    if not clean_id:
        raise ValueError("Invalid adapter_id")

    if any(a["adapter_id"] == clean_id for a in BUILTIN_ADAPTERS):
        raise ValueError(f"Cannot overwrite built-in adapter '{clean_id}'")

    execute_controlled_action(
        db=db,
        action_name="adapter.register_custom",
        params={"adapter_id": clean_id, "name": name, "trust_tier": "LOCAL_CUSTOM"},
    )

    custom: list[dict[str, Any]] = []
    if CUSTOM_ADAPTERS_FILE.exists():
        try:
            data = json.loads(CUSTOM_ADAPTERS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                custom = [c for c in data if c.get("adapter_id") != clean_id]
        except Exception:
            pass

    entry = {
        "adapter_id": clean_id,
        "name": name,
        "version": "0.1.0-local",
        "trust_tier": "LOCAL_CUSTOM",
        "supported_resource_types": supported_resource_types or ["REPOSITORY", "TEST_CONFIG"],
        "capabilities": capabilities or ["test.execute"],
        "binary_resolved": binary_resolved,
        "risk_level": "CONTROLLED",
        "description": description,
        "registered_at": datetime.now(timezone.utc).isoformat(),
    }
    custom.append(entry)
    CUSTOM_ADAPTERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    CUSTOM_ADAPTERS_FILE.write_text(json.dumps(custom, indent=2), encoding="utf-8")
    return entry

