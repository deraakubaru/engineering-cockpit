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
import time
import uuid
from typing import Any
from sqlalchemy.orm import Session

from app.adapters.process_adapter import detect_toolchains
from app.core.config import settings
from app.core.security import sanitize_payload
from app.core.workspace_scope import get_resource_workspace_map, resolve_workspace_resource_ids
from app.db.models import HistoricalEvent, Resource, ResourceCurrentState
from app.domains.actions.orchestrator import execute_controlled_action

WORKSPACE_ROOT = Path("C:/laragon/www")
TEST_REGISTRY_SCRIPT = WORKSPACE_ROOT / "local-sandbox" / "scripts" / "test-runner-registry.cjs"
SQL_LINTER_SCRIPT = WORKSPACE_ROOT / "local-sandbox" / "scripts" / "check-sql-portability.cjs"
TEST_HISTORY_FILE = settings.data_dir / "test_runs_history.json"
CUSTOM_ADAPTERS_FILE = settings.data_dir / "custom_adapters.json"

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
    if not TEST_HISTORY_FILE.exists():
        return []
    try:
        data = json.loads(TEST_HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_test_history(runs: list[dict[str, Any]]) -> None:
    TEST_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    # Keep latest 100 runs bounded
    TEST_HISTORY_FILE.write_text(json.dumps(runs[:100], indent=2), encoding="utf-8")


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


def execute_repository_tests(
    db: Session,
    repo_name: str,
    test_filter: str | None = None,
    test_file: str | None = None,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """
    ADR-030, ADR-034 & ADR-049:
    Execute a repository's official test runner using the verified toolchain binary
    (Laragon PHP 8.3.30 with pdo_sqlite for Laravel backends, Go 1.25 for vis-backend,
    Node 22 for web-daily), enforcing SQLite :memory: safety and recording regression history.
    """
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

    toolchains = detect_toolchains()
    preferred_php = toolchains["php"]["preferred_binary"]
    go_bin = toolchains["go"]["binary"] or "go"
    node_bin = toolchains["node"]["binary"] or "node"

    # Resolve resource IDs
    target_res_id = (test_res.id if test_res else None) or (repo_res.id if repo_res else None)

    # Build command & safe environment
    env = os.environ.copy()
    # Prepend Laragon PHP 8.3 directory to PATH so any child php invocation also resolves Laragon PHP 8.3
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

        if test_file:
            cmd.append(test_file)
        if test_filter:
            cmd.extend(["--filter", test_filter])

    elif "Go" in spec["techStack"]:
        toolchain_used = go_bin
        cmd = [go_bin, "test", "./..."]
        if test_filter:
            cmd.extend(["-run", test_filter])

    elif repo_name == "web-daily":
        toolchain_used = node_bin
        target_tf = test_file
        if not target_tf:
            # Find first .test.js / .test.mjs / .test.ts file for fast verification
            candidates = list((repo_dir / "src").rglob("*.test.*")) if (repo_dir / "src").is_dir() else []
            if candidates:
                target_tf = str(candidates[0].relative_to(repo_dir)).replace("\\", "/")
        if target_tf:
            cmd = [node_bin, "--test", target_tf]
        else:
            cmd = [toolchains["npm"]["binary"] or "npm.cmd", "test"]

    # Audit Gate (CONTROLLED risk tier)
    gate = execute_controlled_action(
        db=db,
        action_name="test.run",
        workspace_id=workspace_id,
        resource_id=target_res_id,
        params={
            "repo_name": repo_name,
            "toolchain": toolchain_used,
            "test_filter": test_filter,
            "test_file": test_file,
        },
        record_historical_event=False,
    )

    t0 = time.perf_counter()
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(repo_dir),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
            creationflags=creation_flags,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        raw_out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        rc = proc.returncode
    except subprocess.TimeoutExpired as exc:
        duration_ms = int((time.perf_counter() - t0) * 1000)
        raw_out = f"Test suite timed out after 45s.\n{(exc.stdout or '')}"
        rc = 124

    counts = _parse_test_counts(raw_out, rc)
    status = "PASSED" if rc == 0 and counts["failed"] == 0 else "FAILED"

    # Regression comparison against previous run for same repo_name
    history = _load_test_history()
    prev_run = next((r for r in history if r.get("repo_name") == repo_name), None)
    if not prev_run:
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

    # Sanitize output excerpt (ADR-034)
    clean_excerpt = str(sanitize_payload(raw_out.strip()))[-3500:]

    run_record = {
        "run_id": str(uuid.uuid4()),
        "workspace_id": workspace_id,
        "repo_name": repo_name,
        "resource_id": target_res_id,
        "framework": spec["testFramework"],
        "command_executed": " ".join(cmd),
        "toolchain_binary": toolchain_used,
        "test_db_tier": spec["testDbTier"],
        "test_filter": test_filter,
        "test_file": test_file,
        "status": status,
        "exit_code": rc,
        "passed_count": counts["passed"],
        "failed_count": counts["failed"],
        "assertions_count": counts["assertions"],
        "duration_ms": duration_ms,
        "regression_status": regression_status,
        "regression_detected": regression_detected,
        "output_excerpt": clean_excerpt,
        "audit_id": gate.get("audit_id"),
        "executed_at": datetime.now(timezone.utc).isoformat(),
    }

    history.insert(0, run_record)
    _save_test_history(history)

    # Update ResourceCurrentState on TEST_CONFIG resource if present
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
            st.state_summary = summary
            st.last_checked_at = now
            st.last_reconciled_at = now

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
                "run_id": run_record["run_id"],
                "repo_name": repo_name,
                "status": status,
                "passed": counts["passed"],
                "failed": counts["failed"],
                "duration_ms": duration_ms,
                "regression_status": regression_status,
            },
            occurred_at=now,
        )
    )
    db.commit()
    return run_record


def run_sql_portability_linter(
    db: Session,
    repo_name: str | None = None,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """
    ADR-030 & Phase C1: Execute `local-sandbox/scripts/check-sql-portability.cjs`
    and validate workspace scope when repo_name + workspace_id are supplied.
    """
    if workspace_id is not None and repo_name and repo_name != "ALL":
        _resolve_repo_resources_and_dir(db, repo_name, workspace_id=workspace_id)

    toolchains = detect_toolchains()
    node_bin = toolchains["node"]["binary"] or "node"
    cmd = [node_bin, str(SQL_LINTER_SCRIPT)]
    if repo_name and repo_name != "ALL":
        cmd.append(f"--repo={repo_name}")

    t0 = time.perf_counter()
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    proc = subprocess.run(
        cmd,
        cwd=str(WORKSPACE_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        creationflags=creation_flags,
    )
    duration_ms = int((time.perf_counter() - t0) * 1000)
    out = proc.stdout or ""

    # Parse individual violations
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

    return {
        "scope": repo_name or "ALL_8_LARAVEL_BACKENDS",
        "backends_scanned": _extract_int("Backends Scanned"),
        "files_scanned": _extract_int("Total Files Scanned"),
        "total_violations": len(violations),
        "status": "CLEAN" if len(violations) == 0 else "VIOLATIONS_FOUND",
        "duration_ms": duration_ms,
        "rule_summary": rule_summary,
        "violations": violations[:150],
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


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

