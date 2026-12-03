"""
Engineering-Aware Discovery & Hybrid Refresh Engine.
Aligned with ADR-006 (Engineering-Aware Discovery), ADR-008..010 (Association & Refresh),
ADR-015 (Relationship Graph), and ADR-016 (Discovery -> Candidate -> Registered Pipeline).
"""
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from sqlalchemy.orm import Session

from app.adapters.git_adapter import compute_git_fingerprint, inspect_git_repository
from app.adapters.process_adapter import check_port_process, detect_toolchains, snapshot_listening_ports_by_port
from app.db.models import (
    Alert,
    HistoricalEvent,
    Resource,
    ResourceConfig,
    ResourceCurrentState,
    ResourceRelationship,
    Workspace,
    WorkspaceResource,
)

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400

# Canonical Daily Ecosystem Port Registry (from SANDBOX-ARCHITECTURE.md & start-sandbox.ps1)
KNOWN_ECOSYSTEM_SERVICE_PORTS: dict[str, int] = {
    "web-daily": 5174,
    "vis-frontend": 5173,
    "backend-pos-daily": 8000,
    "backend-logistic-daily": 8001,
    "backend-marketing-daily": 8002,
    "backend-finance-daily": 8003,
    "backend-operational-daily": 8004,
    "backend-wms-daily": 8005,
    "backend-it-daily": 8006,
    "backend-audit": 8007,
    "rkm_member": 8008,
    "member-triwarna-fix": 8009,
    "triwarna-member-golang": 8010,
    "member-triwarna-website": 5176,
    "vis-backend": 8080,
    "local-sandbox": 8090,
    "engineering-cockpit-backend": 8765,
    "engineering-cockpit-frontend": 5175,
    "Engineering Cockpit-backend": 8765,
    "Engineering Cockpit-frontend": 5175,
}

# Canonical Sandbox Database Schemas & Repository Dependency Matrix (ADR-015 & DEPENDENCY-MATRIX.md)
SANDBOX_MYSQL_SCHEMAS: list[dict[str, str]] = [
    {"name": "sandbox_web_daily", "role": "Core Web Daily & Admin Portal Schema (MySQL :3306)"},
    {"name": "sandbox_daily_finance", "role": "Finance, Banking & MDR Schema (MySQL :3306)"},
    {"name": "sandbox_daily_hris", "role": "Employee, Attendance & Auth Profile Schema (MySQL :3306)"},
    {"name": "sandbox_staging", "role": "SAP B1 Emulated Staging Schema (MySQL :3306)"},
    {"name": "sandbox_daily_pos", "role": "POS Checkout & WMS Storage Schema (MySQL :3306)"},
    {"name": "sandbox_daily_logistic", "role": "DC Inbound/Outbound & PND Schema (MySQL :3306)"},
    {"name": "sandbox_db_email", "role": "Notification & Email Queue Schema (MySQL :3306)"},
    {"name": "sandbox_triwarna_db_email", "role": "Triwarna Member Auth, OTP, Catalog & Stores Schema (MySQL :3306)"},
    {"name": "sandbox_triwarna_rkm_live", "role": "Triwarna Member Loyalty, Vouchers & SAP POS History Schema (MySQL :3306)"},
    {"name": "sandbox_triwarna_staging_ari", "role": "Triwarna Member Notifications & Redemption SO Staging Schema (MySQL :3306)"},
    {"name": "sandbox_triwarna_dailyapps", "role": "Triwarna Member Lottery & ARI_BRANCH Store Schema (MySQL :3306)"},
]

REPO_DATABASE_DEPENDENCIES: dict[str, list[str]] = {
    "backend-pos-daily": ["sandbox_daily_pos", "sandbox_daily_hris", "sandbox_staging", "redis-sandbox (:6379)"],
    "backend-logistic-daily": ["sandbox_daily_logistic", "sandbox_web_daily", "sandbox_daily_hris", "sandbox_db_email", "redis-sandbox (:6379)"],
    "backend-operational-daily": ["sandbox_daily_pos", "sandbox_staging", "sandbox_daily_hris"],
    "backend-finance-daily": ["sandbox_daily_finance", "sandbox_web_daily", "sandbox_daily_hris"],
    "backend-marketing-daily": ["sandbox_web_daily", "sandbox_daily_pos", "sandbox_db_email"],
    "backend-wms-daily": ["sandbox_daily_pos", "sandbox_web_daily", "sandbox_daily_hris"],
    "backend-it-daily": ["sandbox_web_daily", "sandbox_daily_hris"],
    "triwarna-member-golang": ["sandbox_triwarna_db_email", "sandbox_triwarna_rkm_live", "sandbox_triwarna_staging_ari", "sandbox_triwarna_dailyapps"],
    "member-triwarna-fix": ["sandbox_triwarna_db_email", "sandbox_triwarna_rkm_live", "sandbox_triwarna_staging_ari", "sandbox_triwarna_dailyapps"],
}


def is_ntfs_junction_or_symlink(path: Path) -> tuple[bool, str | None]:
    """
    Detect Windows NTFS Directory Junctions or symlinks safely so C:\\laragon\\www\\local-sandbox
    and system-handbook are identified as junctions rather than duplicated physical folders.
    """
    try:
        st = os.lstat(path)
        file_attrs = getattr(st, "st_file_attributes", 0)
        is_reparse = bool(file_attrs & FILE_ATTRIBUTE_REPARSE_POINT) or path.is_symlink()
        resolved = str(path.resolve())
        if is_reparse or os.path.normcase(resolved) != os.path.normcase(str(path)):
            return True, resolved
    except Exception:
        pass
    return False, None


def detect_project_signatures(dir_path: Path) -> dict[str, Any]:
    """Inspect a project directory read-only for frameworks, languages, governance docs, and ports."""
    frameworks: list[str] = []
    languages: list[str] = []
    governance_files: list[str] = []
    detected_port: int | None = None
    service_kind: str | None = None
    test_runner: str | None = None
    build_tool: str | None = None

    for gov in ("AGENTS.md", "CLAUDE.md", ".cursorrules", "README.md"):
        if (dir_path / gov).is_file():
            governance_files.append(gov)
    if (dir_path / "docs" / "codebase" / "INDEX.md").is_file():
        governance_files.append("docs/codebase/INDEX.md")

    # PHP / Laravel
    if (dir_path / "composer.json").is_file():
        languages.append("PHP")
        try:
            comp = json.loads((dir_path / "composer.json").read_text(encoding="utf-8", errors="ignore"))
            deps = {**comp.get("require", {}), **comp.get("require-dev", {})}
            if "laravel/framework" in deps or (dir_path / "artisan").is_file():
                frameworks.append("Laravel")
                service_kind = "Laravel Backend API"
            if "phpunit/phpunit" in deps or (dir_path / "phpunit.xml").is_file():
                test_runner = "PHPUnit (Laragon PHP)"
        except Exception:
            if (dir_path / "artisan").is_file():
                frameworks.append("Laravel")

    # Node / React / Vite / TypeScript
    if (dir_path / "package.json").is_file():
        languages.append("TypeScript/JavaScript")
        try:
            pkg = json.loads((dir_path / "package.json").read_text(encoding="utf-8", errors="ignore"))
            deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
            scripts = pkg.get("scripts", {})
            if "react" in deps:
                frameworks.append("React")
            if "vite" in deps:
                frameworks.append("Vite")
                build_tool = "Vite Build"
                service_kind = "React + Vite SPA"
                dev_script = str(scripts.get("dev", ""))
                port_match = re.search(r"--port\s+(\d+)", dev_script)
                if port_match:
                    detected_port = int(port_match.group(1))
                elif dir_path.name == "web-daily":
                    detected_port = 5173
                else:
                    detected_port = 5174
            if "vitest" in deps or "jest" in deps:
                test_runner = "Vitest / Jest"
            if "start" in scripts and dir_path.name == "local-sandbox":
                service_kind = "Local-Sandbox Mock API Gateway"
                detected_port = 8090
        except Exception:
            pass

    # Go / Gin
    if (dir_path / "go.mod").is_file():
        languages.append("Go")
        frameworks.append("Go / Gin")
        service_kind = "Go REST API Service"
        test_runner = "Go Test"
        build_tool = "Go Build"
        detected_port = 8080

    # Python / FastAPI / Flask
    if (dir_path / "pyproject.toml").is_file() or (dir_path / "requirements.txt").is_file():
        languages.append("Python")
        is_fastapi = False
        try:
            content = ""
            if (dir_path / "pyproject.toml").is_file():
                content += (dir_path / "pyproject.toml").read_text(encoding="utf-8", errors="ignore")
            if (dir_path / "requirements.txt").is_file():
                content += (dir_path / "requirements.txt").read_text(encoding="utf-8", errors="ignore")
            if "fastapi" in content.lower():
                is_fastapi = True
        except Exception:
            pass

        if is_fastapi or (dir_path / "app" / "main.py").is_file():
            frameworks.append("FastAPI")
            service_kind = "Python FastAPI Backend Service"
            if "cockpit" in dir_path.parent.name.lower() or "cockpit" in dir_path.name.lower():
                detected_port = 8765
        else:
            frameworks.append("Python")
            service_kind = "Python Service"
        test_runner = "Pytest"

    # Fallback/override with known Daily Ecosystem port map so every service has deterministic port correlation
    if dir_path.name in KNOWN_ECOSYSTEM_SERVICE_PORTS:
        detected_port = KNOWN_ECOSYSTEM_SERVICE_PORTS[dir_path.name]
        if not service_kind and "PHP" in languages:
            service_kind = "PHP Backend Service"

    return {
        "languages": languages,
        "frameworks": frameworks,
        "governance_files": governance_files,
        "service_kind": service_kind,
        "detected_port": detected_port,
        "test_runner": test_runner,
        "build_tool": build_tool,
    }


def detect_monorepo_subprojects(repo_path: Path) -> list[dict[str, Any]]:
    """
    Inspect subdirectories of a Git repository to detect independent services/applications (ADR-003 & ADR-015).
    Recognizes subfolders like 'frontend', 'backend', 'client', 'server', 'api', or any child dir
    containing its own framework manifest (package.json, pyproject.toml, composer.json, go.mod).
    """
    subprojects: list[dict[str, Any]] = []
    ignored = {
        ".git", ".venv", "venv", ".pytest_cache", "node_modules", "dist",
        "build", ".idea", ".vscode", "document", "documents", ".cockpit_data",
        "__pycache__", "coverage", "logs"
    }
    try:
        if not repo_path.is_dir():
            return subprojects
        for sub in sorted(repo_path.iterdir()):
            if not sub.is_dir() or sub.name.startswith(".") or sub.name.lower() in ignored:
                continue
            sigs = detect_project_signatures(sub)
            if sigs.get("languages") or sigs.get("service_kind"):
                sub_name = f"{repo_path.name}-{sub.name}"
                subprojects.append({
                    "subfolder_name": sub.name,
                    "canonical_name": sub_name,
                    "physical_path": str(sub),
                    "languages": sigs.get("languages", []),
                    "frameworks": sigs.get("frameworks", []),
                    "service_kind": sigs.get("service_kind") or f"{', '.join(sigs.get('frameworks', []))} Sub-service",
                    "detected_port": sigs.get("detected_port") or KNOWN_ECOSYSTEM_SERVICE_PORTS.get(sub_name),
                    "test_runner": sigs.get("test_runner"),
                    "build_tool": sigs.get("build_tool"),
                    "governance_files": sigs.get("governance_files", []),
                })
    except Exception:
        pass
    return subprojects


def _upsert_resource(
    db: Session,
    workspace_id: str,
    resource_type: str,
    canonical_name: str,
    fingerprint: str,
    physical_path: str | None,
    metadata: dict[str, Any],
    auto_register: bool,
    health_status: str = "HEALTHY",
    state_summary: dict[str, Any] | None = None,
    active_port: int | None = None,
    active_pid: int | None = None,
    ownership_mode: str = "UNMANAGED",
    link_membership: bool = False,
) -> Resource:
    """
    Create or update a Resource in the Global Registry.
    C0.A Guard: Workspace membership is only created when `link_membership=True`
    (explicit onboarding/linking) and never silently steals PRIMARY ownership.
    """
    now = datetime.now(timezone.utc)
    res = db.query(Resource).filter(Resource.fingerprint == fingerprint).first()
    is_new = False

    if res is None:
        is_new = True
        res = Resource(
            resource_type=resource_type,
            canonical_name=canonical_name,
            fingerprint=fingerprint,
            physical_path=physical_path,
            registry_status="REGISTERED" if auto_register else "CANDIDATE",
            metadata_json=metadata,
            last_discovered_at=now,
        )
        db.add(res)
        db.flush()
    else:
        # ADR-010: Detect location change or metadata change without overwriting approved status
        if physical_path and res.physical_path and res.physical_path != physical_path:
            metadata["previous_path"] = res.physical_path
            if res.registry_status == "REGISTERED":
                res.registry_status = "CHANGED"
        res.physical_path = physical_path
        res.metadata_json = {**(res.metadata_json or {}), **metadata}
        res.last_discovered_at = now
        if auto_register and res.registry_status == "CANDIDATE":
            res.registry_status = "REGISTERED"
        db.flush()

    # ADR-008 & C0.A: Explicit Primary + Shared Workspace Association (no silent re-linking on re-scan)
    if link_membership:
        existing_assoc = (
            db.query(WorkspaceResource)
            .filter(
                WorkspaceResource.workspace_id == workspace_id,
                WorkspaceResource.resource_id == res.id,
            )
            .first()
        )
        if not existing_assoc:
            has_primary = (
                db.query(WorkspaceResource)
                .filter(
                    WorkspaceResource.resource_id == res.id,
                    WorkspaceResource.association_type == "PRIMARY",
                )
                .first()
            )
            db.add(
                WorkspaceResource(
                    workspace_id=workspace_id,
                    resource_id=res.id,
                    association_type="SHARED" if has_primary else "PRIMARY",
                )
            )

    # ADR-019: Update Current State
    cur_state = db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id == res.id).first()
    if cur_state is None:
        cur_state = ResourceCurrentState(
            resource_id=res.id,
            health_status=health_status,
            ownership_mode=ownership_mode,
            active_pid=active_pid,
            active_port=active_port,
            state_summary=state_summary or {},
            last_checked_at=now,
            last_reconciled_at=now,
        )
        db.add(cur_state)
    else:
        prev_health = cur_state.health_status
        cur_state.health_status = health_status
        cur_state.ownership_mode = ownership_mode
        cur_state.active_pid = active_pid
        cur_state.active_port = active_port
        cur_state.state_summary = state_summary or {}
        cur_state.last_checked_at = now
        cur_state.last_reconciled_at = now

        if prev_health != health_status:
            db.add(
                HistoricalEvent(
                    resource_id=res.id,
                    workspace_id=workspace_id,
                    event_type="STATE_CHANGED",
                    severity="WARNING" if health_status in ("WARNING", "CRITICAL") else "INFO",
                    summary=f"{canonical_name} transitioned from {prev_health} to {health_status}",
                    payload={"previous": prev_health, "current": health_status},
                )
            )

    if is_new:
        db.add(
            HistoricalEvent(
                resource_id=res.id,
                workspace_id=workspace_id,
                event_type="RESOURCE_DISCOVERED",
                severity="INFO",
                summary=f"Discovered {resource_type} '{canonical_name}' ({res.registry_status})",
                payload={"path": physical_path, "type": resource_type},
            )
        )

    return res


def _ensure_relationship(
    db: Session,
    source_id: str,
    target_id: str,
    rel_type: str,
) -> None:
    """ADR-015: Ensure a directed edge exists in the Resource Relationship Graph."""
    exists = (
        db.query(ResourceRelationship)
        .filter(
            ResourceRelationship.source_resource_id == source_id,
            ResourceRelationship.target_resource_id == target_id,
            ResourceRelationship.relationship_type == rel_type,
        )
        .first()
    )
    if not exists:
        db.add(
            ResourceRelationship(
                source_resource_id=source_id,
                target_resource_id=target_id,
                relationship_type=rel_type,
                discovery_source="AUTO_DETECTED",
                is_validated=True,
            )
        )


def _upsert_alert(
    db: Session,
    workspace_id: str,
    resource_id: str,
    rule_code: str,
    severity: str,
    title: str,
    message: str,
) -> None:
    """ADR-020: Trigger or deduplicate an alert in the Dashboard Inbox."""
    fp = hashlib.sha256(f"{workspace_id}:{resource_id}:{rule_code}".encode("utf-8")).hexdigest()[:32]
    alert = db.query(Alert).filter(Alert.fingerprint == fp).first()
    now = datetime.now(timezone.utc)
    if alert is None:
        db.add(
            Alert(
                workspace_id=workspace_id,
                resource_id=resource_id,
                rule_code=rule_code,
                fingerprint=fp,
                severity=severity,
                lifecycle_status="OPEN",
                occurrence_count=1,
                title=title,
                message=message,
                first_triggered_at=now,
                last_triggered_at=now,
            )
        )
    else:
        alert.occurrence_count += 1
        alert.last_triggered_at = now
        alert.message = message
        if alert.lifecycle_status == "RESOLVED":
            alert.lifecycle_status = "OPEN"
            alert.resolved_at = None


def _resolve_alert_if_clear(
    db: Session,
    workspace_id: str,
    resource_id: str,
    rule_code: str,
) -> None:
    """ADR-020: Auto-resolve an open alert when the underlying condition recovers."""
    fp = hashlib.sha256(f"{workspace_id}:{resource_id}:{rule_code}".encode("utf-8")).hexdigest()[:32]
    alert = db.query(Alert).filter(Alert.fingerprint == fp).first()
    if alert and alert.lifecycle_status != "RESOLVED":
        alert.lifecycle_status = "RESOLVED"
        alert.resolved_at = datetime.now(timezone.utc)


def scan_workspace_roots(
    db: Session,
    workspace: Workspace,
    auto_register: bool = False,
    link_new_resources: bool = False,
) -> dict[str, Any]:
    """
    Execute a strictly read-only engineering-aware scan across a Workspace's root_paths.
    Detects Git repos, NTFS junctions, services, local-sandbox harness, test configs, and AI governance.
    When link_new_resources=False (default re-scan), discovered resources remain unassigned/CANDIDATE
    without mutating WorkspaceResource memberships (Phase C0.A).
    """
    def _upsert_scoped(**kwargs: Any) -> Resource:
        kwargs.setdefault("link_membership", link_new_resources)
        return _upsert_resource(**kwargs)
    toolchains = detect_toolchains()
    preferred_php = toolchains["php"]["preferred_binary"]
    ports_snap = snapshot_listening_ports_by_port(
        target_ports={3306, 6379, 8090, *KNOWN_ECOSYSTEM_SERVICE_PORTS.values()}
    )

    discovered_count = 0
    junctions_detected: list[dict[str, str]] = []
    repo_resources_by_name: dict[str, Resource] = {}
    service_resources_by_repo: dict[str, Resource] = {}
    db_resources_by_name: dict[str, Resource] = {}
    sandbox_gateway_res: Resource | None = None
    sandbox_env_res: Resource | None = None

    for root_str in workspace.root_paths:
        root_path = Path(root_str)
        if not root_path.exists() or not root_path.is_dir():
            continue

        # Check if root_path itself is a git repository or a parent workspace directory (like C:\laragon\www)
        entries = [root_path] if (root_path / ".git").exists() else sorted(root_path.iterdir())

        for entry in entries:
            try:
                if not entry.is_dir() or entry.name.startswith("."):
                    continue
            except Exception:
                continue

            is_junc, junc_target = is_ntfs_junction_or_symlink(entry)
            if is_junc and junc_target:
                junctions_detected.append(
                    {"name": entry.name, "path": str(entry), "target": junc_target}
                )
                # Special handling for local-sandbox NTFS junction in C:\laragon\www
                if entry.name == "local-sandbox":
                    port_info = check_port_process(8090, ports_snapshot=ports_snap)
                    sandbox_gateway_res = _upsert_scoped(
                        db=db,
                        workspace_id=workspace.id,
                        resource_type="SERVICE",
                        canonical_name="local-sandbox-gateway (:8090)",
                        fingerprint="svc_local_sandbox_gateway_8090",
                        physical_path=junc_target,
                        metadata={
                            "is_ntfs_junction": True,
                            "junction_source": str(entry),
                            "resolved_target": junc_target,
                            "service_kind": "Node.js Mock API Gateway & Sandbox Harness",
                            "port": 8090,
                            "governance_files": ["AGENTS.md", "CLAUDE.md", "README.md"],
                            "scripts": [
                                "test-runner-registry.cjs",
                                "check-sql-portability.cjs",
                            ],
                        },
                        auto_register=auto_register,
                        health_status="HEALTHY" if port_info["running"] else "STOPPED",
                        state_summary={
                            "port": 8090,
                            "running": port_info["running"],
                            "process_name": port_info["process_name"],
                            "note": "NTFS Junction -> web-daily/local-sandbox",
                        },
                        active_port=8090,
                        active_pid=port_info["pid"],
                        ownership_mode=port_info["ownership_mode"],
                    )
                    discovered_count += 1

                    # Register Sandbox Environment Profile (.env.sandbox templates - zero secret exposure per ADR-034)
                    sandbox_env_res = _upsert_scoped(
                        db=db,
                        workspace_id=workspace.id,
                        resource_type="ENVIRONMENT",
                        canonical_name="local-sandbox-env (.env.sandbox)",
                        fingerprint="env_local_sandbox_profile",
                        physical_path=str(Path(junc_target) / "env-templates"),
                        metadata={
                            "profile_kind": "Isolated Local Sandbox Environment",
                            "zero_production_access": True,
                            "secret_redaction": "ENFORCED (ADR-034)",
                            "template_files": [
                                "web-daily.env.sandbox",
                                "backend-wms-daily.env.sandbox",
                                "backend-finance-daily.env.sandbox",
                                "backend-pos-daily.env.sandbox",
                                "backend-logistic-daily.env.sandbox",
                                "backend-operational-daily.env.sandbox",
                                "backend-marketing-daily.env.sandbox",
                            ],
                        },
                        auto_register=auto_register,
                        health_status="HEALTHY",
                        state_summary={
                            "isolation": "127.0.0.1:3306 (sandbox_* schemas only)",
                            "credentials_exposed": 0,
                        },
                    )
                    discovered_count += 1

                    # Register Laragon MySQL 8.4 sandbox schemas & Redis 5.0 as DATABASE resources (ADR-015)
                    mysql_port_info = check_port_process(3306, ports_snapshot=ports_snap)
                    for schema_def in SANDBOX_MYSQL_SCHEMAS:
                        sname = schema_def["name"]
                        db_res = _upsert_scoped(
                            db=db,
                            workspace_id=workspace.id,
                            resource_type="DATABASE",
                            canonical_name=sname,
                            fingerprint=f"db_mysql_{sname}",
                            physical_path=str(Path(junc_target) / "database" / "init-sandbox-databases.sql"),
                            metadata={
                                "engine": "MySQL 8.4.3 (Laragon)",
                                "port": 3306,
                                "schema_name": sname,
                                "role": schema_def["role"],
                                "sandbox_isolated": True,
                            },
                            auto_register=auto_register,
                            health_status="HEALTHY" if mysql_port_info["running"] else "STOPPED",
                            state_summary={
                                "engine": "MySQL 8.4.3",
                                "port": 3306,
                                "running": mysql_port_info["running"],
                                "role": schema_def["role"],
                            },
                            active_port=3306,
                            active_pid=mysql_port_info["pid"],
                            ownership_mode=mysql_port_info["ownership_mode"],
                        )
                        db_resources_by_name[sname] = db_res
                        discovered_count += 1

                    redis_port_info = check_port_process(6379, ports_snapshot=ports_snap)
                    redis_res = _upsert_scoped(
                        db=db,
                        workspace_id=workspace.id,
                        resource_type="DATABASE",
                        canonical_name="redis-sandbox (:6379)",
                        fingerprint="db_redis_sandbox_6379",
                        physical_path=junc_target,
                        metadata={
                            "engine": "Redis 5.0.14 (Laragon)",
                            "port": 6379,
                            "role": "Distributed Atomic Locks (lock:trx:*) & Replay Cache",
                        },
                        auto_register=auto_register,
                        health_status="HEALTHY" if redis_port_info["running"] else "STOPPED",
                        state_summary={
                            "engine": "Redis 5.0.14",
                            "port": 6379,
                            "running": redis_port_info["running"],
                            "role": "Atomic Locks & Cache",
                        },
                        active_port=6379,
                        active_pid=redis_port_info["pid"],
                        ownership_mode=redis_port_info["ownership_mode"],
                    )
                    db_resources_by_name["redis-sandbox (:6379)"] = redis_res
                    discovered_count += 1
                continue

            # Inspect Repository (Git or Uninitialized Project)
            has_git = (entry / ".git").exists()
            sigs = detect_project_signatures(entry)
            has_sigs = bool(sigs.get("languages") or sigs.get("frameworks") or sigs.get("governance_files"))

            if has_git or has_sigs:
                if has_git:
                    git_info = inspect_git_repository(entry)
                    fp = compute_git_fingerprint(entry)
                else:
                    git_info = {
                        "branch": "uninitialized",
                        "is_dirty": False,
                        "counts": {},
                        "last_commit": "No Git repository",
                        "sensitive_warnings": [],
                        "health_status": "HEALTHY",
                        "git_initialized": False,
                    }
                    fp = f"repo_uninit_{hashlib.sha256(str(entry.resolve()).encode()).hexdigest()[:20]}"

                repo_res = _upsert_scoped(
                    db=db,
                    workspace_id=workspace.id,
                    resource_type="REPOSITORY",
                    canonical_name=entry.name,
                    fingerprint=fp,
                    physical_path=str(entry),
                    metadata={
                        "languages": sigs["languages"],
                        "frameworks": sigs["frameworks"],
                        "governance_files": sigs["governance_files"],
                        "env_files_detected": git_info.get("env_files_detected", []),
                        "is_ntfs_junction": False,
                    },
                    auto_register=auto_register,
                    health_status=git_info.get("health_status", "HEALTHY"),
                    state_summary={
                        "branch": git_info.get("branch"),
                        "is_dirty": git_info.get("is_dirty", False),
                        "counts": git_info.get("counts", {}),
                        "last_commit": git_info.get("last_commit"),
                        "sensitive_warnings": git_info.get("sensitive_warnings", []),
                    },
                )
                repo_resources_by_name[entry.name] = repo_res
                discovered_count += 1

                # Upsert initial ResourceConfig with Laragon PHP toolchain resolution if PHP repo
                if "PHP" in sigs["languages"]:
                    existing_cfg = (
                        db.query(ResourceConfig)
                        .filter(ResourceConfig.resource_id == repo_res.id, ResourceConfig.is_active.is_(True))
                        .first()
                    )
                    if not existing_cfg:
                        db.add(
                            ResourceConfig(
                                resource_id=repo_res.id,
                                workspace_id=workspace.id,
                                revision_number=1,
                                config_payload={
                                    "toolchain_binary_path": preferred_php,
                                    "framework": "Laravel",
                                    "read_only_git": True,
                                },
                                change_reason="Auto-configured Laragon PHP binary resolution (ADR-049)",
                                is_active=True,
                            )
                        )

                # Generate or auto-resolve alerts strictly for REGISTERED repositories (ADR-016 & ADR-020)
                if repo_res.registry_status == "REGISTERED":
                    if git_info.get("sensitive_warnings"):
                        _upsert_alert(
                            db=db,
                            workspace_id=workspace.id,
                            resource_id=repo_res.id,
                            rule_code="GIT_SENSITIVE_FILE_EXPOSED",
                            severity="WARNING",
                            title=f"Sensitive .env file warning in {entry.name}",
                            message="; ".join(git_info["sensitive_warnings"]),
                        )
                    else:
                        _resolve_alert_if_clear(db, workspace.id, repo_res.id, "GIT_SENSITIVE_FILE_EXPOSED")

                    if git_info.get("is_dirty"):
                        total_chg = git_info.get("counts", {}).get("total_changes", 0)
                        _upsert_alert(
                            db=db,
                            workspace_id=workspace.id,
                            resource_id=repo_res.id,
                            rule_code="GIT_UNCOMMITTED_CHANGES",
                            severity="INFO",
                            title=f"Uncommitted changes in {entry.name} ({total_chg} files)",
                            message=(
                                f"Branch '{git_info.get('branch')}' has "
                                f"{git_info['counts']['modified']} modified and "
                                f"{git_info['counts']['untracked']} untracked files."
                            ),
                        )
                    else:
                        _resolve_alert_if_clear(db, workspace.id, repo_res.id, "GIT_UNCOMMITTED_CHANGES")

                # Check for monorepo subprojects (ADR-003 & ADR-015)
                subprojects = detect_monorepo_subprojects(entry)
                if subprojects:
                    created_sub_svcs = []
                    for sp in subprojects:
                        sub_port = sp["detected_port"]
                        sub_fp = f"svc_{fp}_{sp['subfolder_name']}"
                        port_state = check_port_process(sub_port, ports_snapshot=ports_snap) if sub_port else {"running": False, "pid": None, "ownership_mode": "UNMANAGED"}
                        sub_svc_res = _upsert_scoped(
                            db=db,
                            workspace_id=workspace.id,
                            resource_type="SERVICE",
                            canonical_name=sp["canonical_name"],
                            fingerprint=sub_fp,
                            physical_path=sp["physical_path"],
                            metadata={
                                "service_kind": sp["service_kind"],
                                "source_repo": entry.name,
                                "subfolder": sp["subfolder_name"],
                                "default_port": sub_port,
                                "languages": sp["languages"],
                                "frameworks": sp["frameworks"],
                            },
                            auto_register=auto_register,
                            health_status="HEALTHY" if port_state["running"] else "STOPPED",
                            state_summary={
                                "running": port_state["running"],
                                "port": sub_port,
                                "pid": port_state["pid"],
                                "service_kind": sp["service_kind"],
                                "subfolder": sp["subfolder_name"],
                            },
                            active_port=sub_port,
                            active_pid=port_state["pid"],
                            ownership_mode=port_state["ownership_mode"],
                        )
                        service_resources_by_repo[sp["canonical_name"]] = sub_svc_res
                        _ensure_relationship(db, repo_res.id, sub_svc_res.id, "PRODUCES")
                        created_sub_svcs.append(sub_svc_res)
                        discovered_count += 1

                    fe_svc = next((s for s in created_sub_svcs if "frontend" in s.canonical_name.lower()), None)
                    be_svc = next((s for s in created_sub_svcs if "backend" in s.canonical_name.lower()), None)
                    if fe_svc and be_svc:
                        _ensure_relationship(db, fe_svc.id, be_svc.id, "DEPENDS_ON")

                # Create linked Runtime Service resource if single repo service
                elif sigs["service_kind"]:
                    port = sigs["detected_port"]
                    port_state = check_port_process(port, ports_snapshot=ports_snap) if port else {"running": False, "pid": None, "ownership_mode": "UNMANAGED"}
                    svc_res = _upsert_scoped(
                        db=db,
                        workspace_id=workspace.id,
                        resource_type="SERVICE",
                        canonical_name=f"{entry.name}-service",
                        fingerprint=f"svc_{fp}",
                        physical_path=str(entry),
                        metadata={
                            "service_kind": sigs["service_kind"],
                            "source_repo": entry.name,
                            "default_port": port,
                            "toolchain_binary": preferred_php if "PHP" in sigs["languages"] else None,
                        },
                        auto_register=auto_register,
                        health_status="HEALTHY" if port_state["running"] else "STOPPED",
                        state_summary={
                            "running": port_state["running"],
                            "port": port,
                            "pid": port_state["pid"],
                            "service_kind": sigs["service_kind"],
                        },
                        active_port=port,
                        active_pid=port_state["pid"],
                        ownership_mode=port_state["ownership_mode"],
                    )
                    service_resources_by_repo[entry.name] = svc_res
                    _ensure_relationship(db, repo_res.id, svc_res.id, "PRODUCES")
                    discovered_count += 1

                # Create linked Test Configuration resource if detected
                if sigs["test_runner"]:
                    test_res = _upsert_scoped(
                        db=db,
                        workspace_id=workspace.id,
                        resource_type="TEST_CONFIG",
                        canonical_name=f"{entry.name}-tests",
                        fingerprint=f"test_{fp}",
                        physical_path=str(entry),
                        metadata={
                            "runner": sigs["test_runner"],
                            "source_repo": entry.name,
                            "php_binary": preferred_php if "PHP" in sigs["languages"] else None,
                        },
                        auto_register=auto_register,
                        health_status="HEALTHY",
                        state_summary={"runner": sigs["test_runner"], "last_run": "Not executed yet"},
                    )
                    _ensure_relationship(db, test_res.id, repo_res.id, "TESTS")
                    discovered_count += 1

                # Create linked AI Agent Governance resource if AGENTS.md or CLAUDE.md exists
                if any(g in sigs["governance_files"] for g in ("AGENTS.md", "CLAUDE.md", ".cursorrules")):
                    ai_res = _upsert_scoped(
                        db=db,
                        workspace_id=workspace.id,
                        resource_type="AI_AGENT",
                        canonical_name=f"{entry.name}-agent-context",
                        fingerprint=f"agent_{fp}",
                        physical_path=str(entry),
                        metadata={
                            "governance_files": sigs["governance_files"],
                            "source_repo": entry.name,
                            "has_codebase_index": "docs/codebase/INDEX.md" in sigs["governance_files"],
                        },
                        auto_register=auto_register,
                        health_status="HEALTHY",
                        state_summary={
                            "governance_files": sigs["governance_files"],
                            "ready_for_brief": True,
                        },
                    )
                    _ensure_relationship(db, ai_res.id, repo_res.id, "DOCUMENTS")
                    discovered_count += 1

    # Wire cross-repository & database relationships for Daily Ecosystem (ADR-015 & DEPENDENCY-MATRIX.md)
    web_daily_res = repo_resources_by_name.get("web-daily")
    if web_daily_res:
        if sandbox_gateway_res:
            _ensure_relationship(db, web_daily_res.id, sandbox_gateway_res.id, "DEPENDS_ON")
        if sandbox_env_res:
            _ensure_relationship(db, web_daily_res.id, sandbox_env_res.id, "DEPLOYED_TO")
        for rname, rres in repo_resources_by_name.items():
            if rname.startswith("backend-"):
                _ensure_relationship(db, web_daily_res.id, rres.id, "DEPENDS_ON")
                if sandbox_env_res:
                    _ensure_relationship(db, rres.id, sandbox_env_res.id, "DEPLOYED_TO")
                if sandbox_gateway_res and rname in ("backend-pos-daily", "backend-logistic-daily", "backend-audit", "backend-finance-daily", "backend-wms-daily"):
                    _ensure_relationship(db, rres.id, sandbox_gateway_res.id, "DEPENDS_ON")

    # Wire Backend Repositories & Services -> Sandbox MySQL Schemas & Redis (ADR-015)
    for repo_name, db_names in REPO_DATABASE_DEPENDENCIES.items():
        r_obj = repo_resources_by_name.get(repo_name)
        s_obj = service_resources_by_repo.get(repo_name)
        for db_name in db_names:
            db_res = db_resources_by_name.get(db_name)
            if db_res:
                if r_obj:
                    _ensure_relationship(db, r_obj.id, db_res.id, "DEPENDS_ON")
                if s_obj:
                    _ensure_relationship(db, s_obj.id, db_res.id, "DEPENDS_ON")

    if sandbox_gateway_res:
        for gw_db in ("sandbox_web_daily", "sandbox_daily_finance", "sandbox_daily_pos", "redis-sandbox (:6379)"):
            if gw_db in db_resources_by_name:
                _ensure_relationship(db, sandbox_gateway_res.id, db_resources_by_name[gw_db].id, "DEPENDS_ON")

    vis_fe = repo_resources_by_name.get("vis-frontend")
    vis_be = repo_resources_by_name.get("vis-backend")
    if vis_fe and vis_be:
        _ensure_relationship(db, vis_fe.id, vis_be.id, "DEPENDS_ON")

    db.commit()
    return {
        "workspace_id": workspace.id,
        "workspace_name": workspace.name,
        "discovered_or_updated_resources": discovered_count,
        "repositories_found": len(repo_resources_by_name),
        "ntfs_junctions_detected": junctions_detected,
        "toolchains": toolchains,
    }


def preview_scan_workspace_roots(
    db: Session,
    root_paths: list[str],
) -> dict[str, Any]:
    """
    Dry-run strictly read-only preview scan across proposed root_paths (ADR-005, ADR-006, ADR-016).
    Returns valid/invalid paths and discovered items with existing registry state.
    Does NOT mutate any database tables or write to disk.
    """
    valid_paths: list[str] = []
    invalid_paths: list[dict[str, str]] = []

    seen_fps: set[str] = set()
    discovered_items: list[dict[str, Any]] = []
    ntfs_junctions: list[dict[str, str]] = []

    for path_str in root_paths:
        clean_str = path_str.strip()
        if not clean_str:
            continue
        p = Path(clean_str)
        if not p.exists():
            invalid_paths.append({"path": clean_str, "reason": "Path does not exist on disk"})
            continue
        if not p.is_dir():
            invalid_paths.append({"path": clean_str, "reason": "Path is not a directory"})
            continue
        valid_paths.append(clean_str)

        try:
            entries = [p] if (p / ".git").exists() else sorted(p.iterdir())
        except Exception as err:
            invalid_paths.append({"path": clean_str, "reason": f"Permission or access error: {err}"})
            continue

        for entry in entries:
            try:
                if not entry.is_dir() or entry.name.startswith("."):
                    continue
            except Exception:
                continue

            is_junc, junc_target = is_ntfs_junction_or_symlink(entry)
            if is_junc and junc_target:
                ntfs_junctions.append({"name": entry.name, "path": str(entry), "target": junc_target})
                if entry.name == "local-sandbox":
                    fp_harness = "svc_local_sandbox_gateway_8090"
                    if fp_harness not in seen_fps:
                        seen_fps.add(fp_harness)
                        existing_res = db.query(Resource).filter(
                            (Resource.fingerprint == fp_harness) | (Resource.canonical_name == "local-sandbox-gateway (:8090)")
                        ).first()
                        cur_ws_name = None
                        if existing_res:
                            primary_assoc = db.query(WorkspaceResource).filter(
                                WorkspaceResource.resource_id == existing_res.id,
                                WorkspaceResource.association_type == "PRIMARY",
                            ).first()
                            if primary_assoc:
                                p_ws = db.query(Workspace).filter(Workspace.id == primary_assoc.workspace_id).first()
                                cur_ws_name = p_ws.name if p_ws else primary_assoc.workspace_id

                        discovered_items.append({
                            "fingerprint": fp_harness,
                            "canonical_name": "local-sandbox-gateway (:8090)",
                            "resource_type": "SERVICE",
                            "physical_path": junc_target,
                            "service_kind": "Node.js Mock API Gateway & Sandbox Harness",
                            "port": 8090,
                            "is_ntfs_junction": True,
                            "junction_target": junc_target,
                            "is_existing": existing_res is not None,
                            "existing_id": existing_res.id if existing_res else None,
                            "current_primary_workspace": cur_ws_name,
                            "recommended_association": "SHARED" if existing_res else "PRIMARY",
                            "languages": ["TypeScript/JavaScript"],
                            "frameworks": ["Express / Node.js"],
                            "governance_files": ["AGENTS.md", "CLAUDE.md"],
                        })
                continue

            has_git = (entry / ".git").exists()
            sigs = detect_project_signatures(entry)
            has_sigs = bool(sigs.get("languages") or sigs.get("frameworks") or sigs.get("governance_files"))

            if has_git or has_sigs:
                if has_git:
                    git_info = inspect_git_repository(entry)
                    fp = compute_git_fingerprint(entry)
                else:
                    git_info = {
                        "branch": "uninitialized",
                        "is_dirty": False,
                        "last_commit": "No Git repository",
                        "git_initialized": False,
                    }
                    fp = f"repo_uninit_{hashlib.sha256(str(entry.resolve()).encode()).hexdigest()[:20]}"

                if fp in seen_fps:
                    continue
                seen_fps.add(fp)

                existing_res = db.query(Resource).filter(
                    (Resource.fingerprint == fp) | (Resource.canonical_name == entry.name)
                ).first()

                cur_ws_name = None
                if existing_res:
                    primary_assoc = db.query(WorkspaceResource).filter(
                        WorkspaceResource.resource_id == existing_res.id,
                        WorkspaceResource.association_type == "PRIMARY",
                    ).first()
                    if primary_assoc:
                        p_ws = db.query(Workspace).filter(Workspace.id == primary_assoc.workspace_id).first()
                        cur_ws_name = p_ws.name if p_ws else primary_assoc.workspace_id

                subprojects = detect_monorepo_subprojects(entry)

                discovered_items.append({
                    "fingerprint": fp,
                    "canonical_name": entry.name,
                    "resource_type": "REPOSITORY",
                    "physical_path": str(entry),
                    "languages": sigs.get("languages", []),
                    "frameworks": sigs.get("frameworks", []),
                    "branch": git_info.get("branch", "unknown"),
                    "is_dirty": git_info.get("is_dirty", False),
                    "last_commit": git_info.get("last_commit"),
                    "git_initialized": has_git,
                    "service_kind": sigs.get("service_kind"),
                    "detected_port": sigs.get("detected_port") or KNOWN_ECOSYSTEM_SERVICE_PORTS.get(entry.name),
                    "test_runner": sigs.get("test_runner"),
                    "governance_files": sigs.get("governance_files", []),
                    "is_ntfs_junction": False,
                    "junction_target": None,
                    "is_existing": existing_res is not None,
                    "existing_id": existing_res.id if existing_res else None,
                    "current_primary_workspace": cur_ws_name,
                    "recommended_association": "SHARED" if existing_res else "PRIMARY",
                    "is_monorepo": len(subprojects) > 0,
                    "subproject_count": len(subprojects),
                })

                # If monorepo subprojects exist, add each as a distinct SERVICE discovered item (ADR-003 & ADR-015)
                if subprojects:
                    for sp in subprojects:
                        sub_fp = f"svc_{fp}_{sp['subfolder_name']}"
                        if sub_fp in seen_fps:
                            continue
                        seen_fps.add(sub_fp)

                        existing_sub = db.query(Resource).filter(
                            (Resource.fingerprint == sub_fp) |
                            (Resource.canonical_name == sp["canonical_name"]) |
                            (Resource.physical_path == sp["physical_path"])
                        ).first()

                        cur_sub_ws_name = None
                        if existing_sub:
                            p_assoc = db.query(WorkspaceResource).filter(
                                WorkspaceResource.resource_id == existing_sub.id,
                                WorkspaceResource.association_type == "PRIMARY",
                            ).first()
                            if p_assoc:
                                p_ws = db.query(Workspace).filter(Workspace.id == p_assoc.workspace_id).first()
                                cur_sub_ws_name = p_ws.name if p_ws else p_assoc.workspace_id

                        discovered_items.append({
                            "fingerprint": sub_fp,
                            "canonical_name": sp["canonical_name"],
                            "resource_type": "SERVICE",
                            "physical_path": sp["physical_path"],
                            "languages": sp["languages"],
                            "frameworks": sp["frameworks"],
                            "service_kind": sp["service_kind"],
                            "detected_port": sp["detected_port"],
                            "test_runner": sp["test_runner"],
                            "governance_files": sp["governance_files"],
                            "is_subproject": True,
                            "subfolder_name": sp["subfolder_name"],
                            "parent_repo_name": entry.name,
                            "is_ntfs_junction": False,
                            "junction_target": None,
                            "is_existing": existing_sub is not None,
                            "existing_id": existing_sub.id if existing_sub else None,
                            "current_primary_workspace": cur_sub_ws_name,
                            "recommended_association": "SHARED" if existing_sub else "PRIMARY",
                        })

    return {
        "valid_paths": valid_paths,
        "invalid_paths": invalid_paths,
        "discovered_items": discovered_items,
        "ntfs_junctions_detected": ntfs_junctions,
    }


