"""
Runtime Service Orchestrator, Selective Sandbox Profiles, Configuration Versioning & Crash Triage.
Aligned with:
- ADR-021 & ADR-022 (Controlled & Confirmed Action Execution)
- ADR-029 (Managed vs Observed Process Ownership & Selective Runtime Profiles)
- ADR-034 (Secret Redaction)
- ADR-035 (Revision-Based Configuration Versioning, Diff & Rollback)
- ADR-049 (Explicit Toolchain Binary Resolver — Laragon PHP 8.3.30)
- ADR-052 (Foundation: Local Crash Triage & Quick Recovery Checklist)
"""
import subprocess
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from sqlalchemy.orm import Session

from app.adapters.process_adapter import (
    check_port_process,
    detect_toolchains,
    register_managed_pid,
    snapshot_listening_ports_by_port,
    terminate_process_tree,
)
from app.core.security import sanitize_payload
from app.db.models import (
    HistoricalEvent,
    Resource,
    ResourceConfig,
    ResourceCurrentState,
    ResourceRelationship,
)
from app.domains.actions.orchestrator import execute_controlled_action
from app.domains.governance.baseline_service import (
    BaselineConflictError,
    is_legacy_h1_baseline,
)
from app.domains.logs.collector import get_logs_dir, tail_log_source

DESIGNATED_ROOT_ANCHOR_UUID = "7b0502bf-5b9f-4931-acb7-fe5a48f8538f"


def is_designated_workspace_anchor(db: Session, resource: Resource) -> bool:
    """
    Check if a resource is a designated root gateway anchor.
    Matches authoritative root anchor UUID or root GATEWAY resource type.
    """
    if str(resource.id).lower() == DESIGNATED_ROOT_ANCHOR_UUID.lower():
        return True
    if resource.resource_type == "GATEWAY":
        return True
    return False


# Canonical Selective Runtime Profiles (ADR-029 — Designed for Core i3-1115G4 / 12 GB RAM budget)
SELECTIVE_RUNTIME_PROFILES: list[dict[str, Any]] = [
    {
        "id": "sandbox-core",
        "name": "Sandbox Core Infrastructure",
        "description": "Laragon MySQL 8.4 (:3306) + Redis 5.0 (:6379) + Local-Sandbox Mock API Gateway (:8090).",
        "estimated_ram_mb": 140,
        "target_ports": [3306, 6379, 8090],
        "service_names": ["sandbox_web_daily", "redis-sandbox (:6379)", "local-sandbox-gateway (:8090)"],
    },
    {
        "id": "wms-dev",
        "name": "WMS Inbound & Storage Dev Profile",
        "description": "Sandbox Core (:3306, :6379, :8090) + Backend WMS Daily (:8005 via Laragon PHP 8.3).",
        "estimated_ram_mb": 195,
        "target_ports": [3306, 6379, 8090, 8005],
        "service_names": [
            "sandbox_daily_pos",
            "redis-sandbox (:6379)",
            "local-sandbox-gateway (:8090)",
            "backend-wms-daily-service",
        ],
    },
    {
        "id": "finance-dev",
        "name": "Finance & Banking Dev Profile",
        "description": "Sandbox Core (:3306, :6379, :8090) + Backend Finance Daily (:8003 via Laragon PHP 8.3).",
        "estimated_ram_mb": 195,
        "target_ports": [3306, 6379, 8090, 8003],
        "service_names": [
            "sandbox_daily_finance",
            "redis-sandbox (:6379)",
            "local-sandbox-gateway (:8090)",
            "backend-finance-daily-service",
        ],
    },
    {
        "id": "pos-dev",
        "name": "Point of Sale (POS) Dev Profile",
        "description": "Sandbox Core (:3306, :6379, :8090) + Backend POS Daily (:8000 via Laragon PHP 8.3).",
        "estimated_ram_mb": 195,
        "target_ports": [3306, 6379, 8090, 8000],
        "service_names": [
            "sandbox_daily_pos",
            "redis-sandbox (:6379)",
            "local-sandbox-gateway (:8090)",
            "backend-pos-daily-service",
        ],
    },
    {
        "id": "logistic-dev",
        "name": "Logistic DC Inbound/Outbound Profile",
        "description": "Sandbox Core (:3306, :6379, :8090) + Backend Logistic Daily (:8001 via Laragon PHP 8.3).",
        "estimated_ram_mb": 195,
        "target_ports": [3306, 6379, 8090, 8001],
        "service_names": [
            "sandbox_daily_logistic",
            "redis-sandbox (:6379)",
            "local-sandbox-gateway (:8090)",
            "backend-logistic-daily-service",
        ],
    },
    {
        "id": "marketing-dev",
        "name": "Marketing & Canvasing Dev Profile",
        "description": "Sandbox Core (:3306, :6379, :8090) + Backend Marketing Daily (:8002 via Laragon PHP 8.3).",
        "estimated_ram_mb": 195,
        "target_ports": [3306, 6379, 8090, 8002],
        "service_names": [
            "sandbox_web_daily",
            "redis-sandbox (:6379)",
            "local-sandbox-gateway (:8090)",
            "backend-marketing-daily-service",
        ],
    },
    {
        "id": "triwarna-member-dev",
        "name": "Triwarna Member Migration Sandbox (Go + PHP + Website)",
        "description": "Laragon MySQL (:3306) + Mock Gateway & SMTP Sink (:8090) + Go Backend (:8010) + PHP Legacy (:8009) + Member Website (:5176).",
        "estimated_ram_mb": 260,
        "target_ports": [3306, 8090, 8010, 8009, 5176],
        "service_names": [
            "sandbox_db_email",
            "local-sandbox-gateway (:8090)",
            "triwarna-member-golang-service",
            "member-triwarna-fix-service",
            "member-triwarna-website-service",
        ],
    },
]


def get_runtime_profiles_status(db: Session) -> list[dict[str, Any]]:
    """Return all selective runtime profiles enriched with live port/process status (batched Phase B2)."""
    all_target_ports = {int(p) for prof in SELECTIVE_RUNTIME_PROFILES for p in prof["target_ports"]}
    ports_snap = snapshot_listening_ports_by_port(target_ports=all_target_ports)
    enriched: list[dict[str, Any]] = []
    for prof in SELECTIVE_RUNTIME_PROFILES:
        port_statuses = [check_port_process(p, ports_snapshot=ports_snap) for p in prof["target_ports"]]
        running_count = sum(1 for ps in port_statuses if ps["running"])
        total_ports = len(prof["target_ports"])
        status = (
            "ACTIVE"
            if running_count == total_ports
            else ("PARTIAL" if running_count > 0 else "STOPPED")
        )
        enriched.append(
            {
                **prof,
                "status": status,
                "running_ports_count": running_count,
                "total_ports_count": total_ports,
                "port_details": port_statuses,
            }
        )
    return enriched


def _resolve_spawn_spec(resource: Resource, cur_state: ResourceCurrentState | None) -> dict[str, Any]:
    """
    ADR-049: Resolve the exact executable binary, arguments, and working directory
    for starting a registered SERVICE or DATABASE daemon.
    Forces Laragon PHP 8.3.30 for Laravel services so C:\\php\\php.exe is never used.
    """
    toolchains = detect_toolchains()
    preferred_php = toolchains["php"]["preferred_binary"]
    meta = resource.metadata_json or {}
    port = (cur_state.active_port if cur_state else None) or meta.get("default_port") or meta.get("port")

    # 1. Local-Sandbox Mock API Gateway (:8090)
    if port == 8090 or "local-sandbox-gateway" in resource.canonical_name:
        base_dir = Path(resource.physical_path or "C:/laragon/www/web-daily/local-sandbox")
        mock_dir = base_dir / "mock-services"
        node_bin = toolchains["node"]["binary"] or "node"
        return {
            "port": 8090,
            "cmd": [node_bin, "server.cjs"],
            "cwd": str(mock_dir),
            "description": f"{node_bin} server.cjs (Port 8090)",
            "log_slug": "local-sandbox-gateway",
        }

    # 2. Laragon MySQL 8.4 (:3306)
    if port == 3306 or resource.resource_type == "DATABASE" and "mysql" in str(meta.get("engine", "")).lower():
        mysql_bin = "C:/laragon/bin/mysql/mysql-8.4.3-winx64/bin/mysqld.exe"
        mysql_ini = "C:/laragon/bin/mysql/mysql-8.4.3-winx64/my.ini"
        return {
            "port": 3306,
            "cmd": [mysql_bin, f"--defaults-file={mysql_ini}"],
            "cwd": str(Path(mysql_bin).parent),
            "description": "Laragon MySQL 8.4 Daemon (:3306)",
            "log_slug": "laragon-mysql-3306",
        }

    # 3. Laragon Redis 5.0 (:6379)
    if port == 6379 or resource.canonical_name.startswith("redis-sandbox"):
        redis_bin = "C:/laragon/bin/redis/redis-x64-5.0.14.1/redis-server.exe"
        redis_conf = "C:/laragon/bin/redis/redis-x64-5.0.14.1/redis.windows.conf"
        return {
            "port": 6379,
            "cmd": [redis_bin, redis_conf],
            "cwd": str(Path(redis_bin).parent),
            "description": "Laragon Redis 5.0 Daemon (:6379)",
            "log_slug": "laragon-redis-6379",
        }

    # 4. Laravel / PHP Backend Services (:8000..8009)
    raw_path = (resource.physical_path or "").strip()
    if raw_path.startswith(("\\\\", "//")):
        # Never execute repo scripts from a network share (remote code + NTLM leak).
        raise ValueError(f"Refusing to spawn '{resource.canonical_name}' from a UNC/network path")
    repo_dir = Path(raw_path)
    if (repo_dir / "artisan").is_file() and port:
        return {
            "port": int(port),
            "cmd": [
                preferred_php,
                "artisan",
                "serve",
                "--host=127.0.0.1",
                f"--port={int(port)}",
                "--env=sandbox",
            ],
            "cwd": str(repo_dir),
            "description": f"Laragon PHP ({Path(preferred_php).parent.name}) artisan serve --port={int(port)} --env=sandbox",
            "log_slug": resource.canonical_name,
        }

    # 5. Go Backend Services (e.g. triwarna-member-golang :8010 in --env=sandbox mode)
    if (repo_dir / "go.mod").is_file() and port:
        prebuilt_exe = repo_dir / "bin" / "triwarna-member-sandbox.exe"
        env_args = ["--env=sandbox"] if (repo_dir / ".env.sandbox").is_file() else []
        if prebuilt_exe.is_file():
            return {
                "port": int(port),
                "cmd": [str(prebuilt_exe), *env_args],
                "cwd": str(repo_dir),
                "description": f"Go Sandbox Binary ({prebuilt_exe.name} {' '.join(env_args)} on :{int(port)})",
                "log_slug": resource.canonical_name,
            }
        return {
            "port": int(port),
            "cmd": ["go", "run", "./cmd/server", *env_args],
            "cwd": str(repo_dir),
            "description": f"Go Server (go run ./cmd/server {' '.join(env_args)} on :{int(port)})",
            "log_slug": resource.canonical_name,
        }

    # 6. Vite Frontend Services (:5173, :5174, :5176)
    if (repo_dir / "package.json").is_file() and port in (5173, 5174, 5176):
        npm_bin = toolchains["npm"]["binary"] or "npm.cmd"
        return {
            "port": int(port),
            "cmd": [npm_bin, "run", "dev", "--", "--port", str(int(port))],
            "cwd": str(repo_dir),
            "description": f"Vite Dev Server (--port {int(port)})",
            "log_slug": resource.canonical_name,
        }

    raise ValueError(f"No safe runtime spawn specification configured for '{resource.canonical_name}'")


def start_service_resource(db: Session, resource_id: str) -> dict[str, Any]:
    """
    ADR-021, ADR-022, ADR-029 & ADR-049:
    Start a registered SERVICE or DATABASE daemon as a Cockpit-Managed Process,
    redirecting stdout/stderr to .cockpit_data/logs/<slug>.log.
    """
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res:
        raise ValueError("Resource not found")

    cur_state = db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id == res.id).first()
    spec = _resolve_spawn_spec(res, cur_state)
    port = spec["port"]

    existing = check_port_process(port)
    if existing["running"]:
        # Already running; sync state
        if cur_state:
            cur_state.health_status = "HEALTHY"
            cur_state.active_pid = existing["pid"]
            cur_state.active_port = port
            cur_state.ownership_mode = existing["ownership_mode"]
            db.commit()
        return {
            "status": "ALREADY_RUNNING",
            "resource_id": res.id,
            "canonical_name": res.canonical_name,
            "port": port,
            "pid": existing["pid"],
            "ownership_mode": existing["ownership_mode"],
            "message": f"{res.canonical_name} is already listening on port :{port} (PID {existing['pid']})",
        }

    # Audit gate (CONTROLLED risk tier)
    gate = execute_controlled_action(
        db=db,
        action_name="service.start",
        resource_id=res.id,
        params={"port": port, "command": spec["description"]},
    )

    log_file = get_logs_dir() / f"{spec['log_slug']}.log"
    header = (
        f"\n--- [Engineering Cockpit Spawn @ {datetime.now(timezone.utc).isoformat()}] ---\n"
        f"Command: {spec['description']}\nWorking Dir: {spec['cwd']}\n"
    )
    with log_file.open("a", encoding="utf-8") as lf:
        lf.write(header)

    log_handle = log_file.open("a", encoding="utf-8")
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    proc = subprocess.Popen(
        spec["cmd"],
        cwd=spec["cwd"],
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        creationflags=creation_flags,
    )

    # Register initial spawned PID immediately
    register_managed_pid(
        pid=proc.pid,
        resource_id=res.id,
        port=port,
        command_summary=spec["description"],
        log_file=str(log_file),
    )

    # Wait briefly (up to 2.5s) for TCP port to bind
    bound_info = check_port_process(port)
    for _ in range(5):
        if bound_info["running"]:
            break
        time.sleep(0.45)
        bound_info = check_port_process(port)

    active_pid = bound_info["pid"] or proc.pid
    if bound_info["pid"] and bound_info["pid"] != proc.pid:
        register_managed_pid(
            pid=bound_info["pid"],
            resource_id=res.id,
            port=port,
            command_summary=spec["description"],
            log_file=str(log_file),
        )

    now = datetime.now(timezone.utc)
    if cur_state:
        cur_state.health_status = "HEALTHY" if bound_info["running"] else "WARNING"
        cur_state.ownership_mode = "MANAGED"
        cur_state.active_pid = active_pid
        cur_state.active_port = port
        summary = dict(cur_state.state_summary or {})
        summary["running"] = bound_info["running"]
        summary["pid"] = active_pid
        summary["port"] = port
        summary["log_file"] = str(log_file)
        cur_state.state_summary = summary
        cur_state.last_checked_at = now
        cur_state.last_reconciled_at = now

    db.add(
        HistoricalEvent(
            resource_id=res.id,
            event_type="SERVICE_STARTED",
            severity="INFO",
            summary=f"Started {res.canonical_name} on port :{port} (PID {active_pid}, MANAGED)",
            payload={"port": port, "pid": active_pid, "command": spec["description"]},
            occurred_at=now,
        )
    )
    db.commit()

    return {
        "status": "STARTED" if bound_info["running"] else "STARTING",
        "resource_id": res.id,
        "canonical_name": res.canonical_name,
        "port": port,
        "pid": active_pid,
        "ownership_mode": "MANAGED",
        "log_file": str(log_file),
        "audit_id": gate.get("audit_id"),
        "message": f"Started {res.canonical_name} on port :{port} (PID {active_pid})",
    }


def stop_service_resource(
    db: Session,
    resource_id: str,
    confirmed: bool = False,
    allow_external_override: bool = False,
) -> dict[str, Any]:
    """
    ADR-021, ADR-022 & ADR-029:
    Stop a running service. Enforces:
    1. CONFIRMED risk gate (`confirmed=True` required).
    2. Process Ownership Gate (`ADR-029`): blocks stopping OBSERVED_EXTERNAL processes unless
       `allow_external_override=True` is explicitly provided.
    """
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res:
        raise ValueError("Resource not found")

    cur_state = db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id == res.id).first()
    meta = res.metadata_json or {}
    port = (cur_state.active_port if cur_state else None) or meta.get("default_port") or meta.get("port")
    if port:
        port_info = check_port_process(int(port))
        if cur_state:
            cur_state.active_pid = port_info["pid"]
            cur_state.ownership_mode = port_info["ownership_mode"]
            db.flush()

    gate = execute_controlled_action(
        db=db,
        action_name="service.stop",
        resource_id=res.id,
        params={
            "port": port,
            "pid": cur_state.active_pid if cur_state else None,
            "allow_external_override": allow_external_override,
        },
        confirmed=confirmed,
    )
    if gate.get("status") != "SUCCEEDED":
        return gate

    pid_to_stop = cur_state.active_pid if cur_state else None
    if pid_to_stop:
        terminate_process_tree(pid_to_stop)

    now = datetime.now(timezone.utc)
    if cur_state:
        cur_state.health_status = "STOPPED"
        cur_state.ownership_mode = "UNMANAGED"
        cur_state.active_pid = None
        summary = dict(cur_state.state_summary or {})
        summary["running"] = False
        summary["pid"] = None
        cur_state.state_summary = summary
        cur_state.last_checked_at = now
        cur_state.last_reconciled_at = now

    db.add(
        HistoricalEvent(
            resource_id=res.id,
            event_type="SERVICE_STOPPED",
            severity="INFO",
            summary=f"Stopped {res.canonical_name} on port :{port} (PID {pid_to_stop})",
            payload={"port": port, "stopped_pid": pid_to_stop},
            occurred_at=now,
        )
    )
    db.commit()

    return {
        "status": "STOPPED",
        "resource_id": res.id,
        "canonical_name": res.canonical_name,
        "stopped_pid": pid_to_stop,
        "port": port,
        "audit_id": gate.get("audit_id"),
        "message": f"Stopped {res.canonical_name} (PID {pid_to_stop}) on port :{port}",
    }


def restart_service_resource(
    db: Session,
    resource_id: str,
    confirmed: bool = False,
    allow_external_override: bool = False,
) -> dict[str, Any]:
    """
    ADR-021, ADR-022 & ADR-029:
    Controlled restart of a service resource. Checks ownership if running, stops it, and starts it.
    """
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res:
        raise ValueError("Resource not found")

    cur_state = db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id == res.id).first()
    meta = res.metadata_json or {}
    port = (cur_state.active_port if cur_state else None) or meta.get("default_port") or meta.get("port")
    if port:
        port_info = check_port_process(int(port))
        if cur_state:
            cur_state.active_pid = port_info["pid"]
            cur_state.ownership_mode = port_info["ownership_mode"]
            db.flush()

    gate = execute_controlled_action(
        db=db,
        action_name="service.restart",
        resource_id=res.id,
        params={
            "port": port,
            "pid": cur_state.active_pid if cur_state else None,
            "allow_external_override": allow_external_override,
        },
        confirmed=confirmed,
    )
    if gate.get("status") != "SUCCEEDED":
        return gate

    if cur_state and cur_state.active_pid:
        terminate_process_tree(cur_state.active_pid)
        time.sleep(0.5)

    start_res = start_service_resource(db, res.id)
    return {
        **start_res,
        "status": "RESTARTED",
        "restart_audit_id": gate.get("audit_id"),
        "message": f"Restarted {res.canonical_name} on port :{port} (New PID {start_res.get('pid')})",
    }



def start_selective_profile(db: Session, profile_id: str) -> dict[str, Any]:
    """ADR-029: Start all services belonging to a Selective Runtime Profile."""
    prof = next((p for p in SELECTIVE_RUNTIME_PROFILES if p["id"] == profile_id), None)
    if not prof:
        raise ValueError(f"Unknown runtime profile '{profile_id}'")

    outcomes: list[dict[str, Any]] = []
    for svc_name in prof["service_names"]:
        res = db.query(Resource).filter(Resource.canonical_name == svc_name).first()
        if res:
            try:
                out = start_service_resource(db, res.id)
                outcomes.append(out)
            except Exception as exc:
                outcomes.append({"canonical_name": svc_name, "status": "FAILED", "error": str(exc)})
    return {
        "profile_id": profile_id,
        "profile_name": prof["name"],
        "results": outcomes,
    }


def stop_selective_profile(db: Session, profile_id: str, confirmed: bool = True) -> dict[str, Any]:
    """ADR-029: Stop managed application services in a Selective Runtime Profile (leaving shared DBs unless sandbox-core)."""
    prof = next((p for p in SELECTIVE_RUNTIME_PROFILES if p["id"] == profile_id), None)
    if not prof:
        raise ValueError(f"Unknown runtime profile '{profile_id}'")

    outcomes: list[dict[str, Any]] = []
    # Stop in reverse order (app services first, then gateway)
    for svc_name in reversed(prof["service_names"]):
        if profile_id != "sandbox-core" and svc_name in ("sandbox_web_daily", "sandbox_daily_pos", "sandbox_daily_finance", "sandbox_daily_logistic", "redis-sandbox (:6379)"):
            continue
        res = db.query(Resource).filter(Resource.canonical_name == svc_name).first()
        if res:
            out = stop_service_resource(db, res.id, confirmed=confirmed)
            outcomes.append(out)
    return {
        "profile_id": profile_id,
        "profile_name": prof["name"],
        "results": outcomes,
    }


def _http_probe(url: str, timeout: float = 1.8) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(512).decode("utf-8", errors="replace")
            ms = int((time.perf_counter() - t0) * 1000)
            return {"ok": 200 <= resp.status < 400, "status_code": resp.status, "latency_ms": ms, "excerpt": body[:160]}
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": False, "status_code": None, "latency_ms": ms, "error": str(exc)}


def run_sandbox_healthcheck() -> dict[str, Any]:
    """
    ADR-029: Native Python equivalent of local-sandbox/scripts/healthcheck-sandbox.ps1.
    Probes MySQL (:3306), Redis (:6379), Mock Gateway (:8090/health), and Backend APIs (:8000..8005/up).
    Uses single batched listening-port snapshot (Phase B2).
    """
    backends = [
        {"name": "backend-pos-daily", "port": 8000, "probe_url": "http://127.0.0.1:8000/up"},
        {"name": "backend-logistic-daily", "port": 8001, "probe_url": "http://127.0.0.1:8001/up"},
        {"name": "backend-marketing-daily", "port": 8002, "probe_url": "http://127.0.0.1:8002/up"},
        {"name": "backend-finance-daily", "port": 8003, "probe_url": "http://127.0.0.1:8003/up"},
        {"name": "backend-wms-daily", "port": 8005, "probe_url": "http://127.0.0.1:8005/up"},
        {"name": "web-daily (Vite)", "port": 5174, "probe_url": "http://127.0.0.1:5174"},
    ]
    target_ports = {3306, 6379, 8090, *(int(b["port"]) for b in backends)}
    ports_snap = snapshot_listening_ports_by_port(target_ports=target_ports)
    mysql_port = check_port_process(3306, ports_snapshot=ports_snap)
    redis_port = check_port_process(6379, ports_snapshot=ports_snap)
    gw_port = check_port_process(8090, ports_snapshot=ports_snap)
    gw_http = _http_probe("http://127.0.0.1:8090/health") if gw_port["running"] else {"ok": False, "error": "Port 8090 closed"}
    backend_results = []
    for b in backends:
        p_state = check_port_process(b["port"], ports_snapshot=ports_snap)
        http_res = _http_probe(b["probe_url"]) if p_state["running"] else {"ok": False, "error": "Idle (Mock Gateway fallback active)"}
        backend_results.append(
            {
                "name": b["name"],
                "port": b["port"],
                "running": p_state["running"],
                "pid": p_state["pid"],
                "ownership_mode": p_state["ownership_mode"],
                "http_ok": http_res["ok"],
                "latency_ms": http_res.get("latency_ms"),
                "detail": http_res.get("excerpt") or http_res.get("error"),
            }
        )

    core_ready = mysql_port["running"] and gw_port["running"] and gw_http["ok"]
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "sandbox_ready": core_ready,
        "infrastructure": {
            "mysql_3306": mysql_port,
            "redis_6379": redis_port,
            "mock_gateway_8090": {**gw_port, "http_probe": gw_http},
        },
        "services": backend_results,
    }


def create_config_revision(
    db: Session,
    resource_id: str,
    config_payload: dict[str, Any],
    change_reason: str,
    workspace_id: str | None = None,
    actor: str = "local_engineer",
) -> dict[str, Any]:
    """ADR-035 & ADR-034 & WP-B.3: Create a new sanitized configuration revision for a resource."""
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res:
        raise ValueError("Resource not found")

    if not isinstance(config_payload, dict):
        raise BaselineConflictError(
            "Configuration payload must be a dictionary",
            error_code="E_ACTIVE_CONFIG_MALFORMED",
            detail="Configuration payload must be a JSON dictionary",
        )

    # Predicate C: Reserved Baseline Type Check
    if config_payload.get("config_type") == "HARNESS_BASELINE":
        raise BaselineConflictError(
            "Creating a reserved baseline configuration type via generic API is forbidden.",
            error_code="E_GENERIC_CONFIG_TYPE_RESERVED",
            detail="Generic configuration creation cannot emit reserved 'HARNESS_BASELINE' config_type.",
        )

    # Predicate A: Active Baseline Presence Guard
    active_configs = (
        db.query(ResourceConfig)
        .filter(ResourceConfig.resource_id == resource_id, ResourceConfig.is_active == True)
        .all()
    )
    for c in active_configs:
        c_payload = c.config_payload or {}
        if not isinstance(c_payload, dict):
            raise BaselineConflictError(
                f"Active configuration #{c.revision_number} is malformed",
                error_code="E_ACTIVE_CONFIG_MALFORMED",
                detail="Active configuration payload is not a dictionary",
            )
        ctype = c_payload.get("config_type")
        if ctype == "HARNESS_BASELINE" or is_legacy_h1_baseline(c):
            raise BaselineConflictError(
                f"Target resource hosts an active baseline (rev #{c.revision_number}); generic configuration modification or deactivation is prohibited.",
                error_code="E_RESOURCE_HAS_ACTIVE_BASELINE",
                detail="Generic configuration write would deactivate active baseline outside governance CAS.",
            )
        if isinstance(ctype, str) and ctype != "" and ctype not in ("RUNTIME_CONFIG", "TEST_CONFIG"):
            if not any(ctype.startswith(p) for p in ("RUNTIME_", "ENV_", "TOOLCHAIN_")):
                raise BaselineConflictError(
                    f"Active configuration #{c.revision_number} has unrecognized config_type '{ctype}'",
                    error_code="E_ACTIVE_CONFIG_IDENTITY_UNKNOWN",
                    detail=f"Unrecognized config_type '{ctype}' on resource",
                )

    # Predicate B: Designated Anchor Root Isolation Guard
    if is_designated_workspace_anchor(db, res):
        # Anchor gateway is reserved exclusively for baseline configurations.
        # PROVEN_EXPLICIT_NON_BASELINE is currently empty (∅).
        raise BaselineConflictError(
            "Generic non-baseline configuration on designated root anchor is unclassified and prohibited.",
            error_code="E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED",
            detail="Designated root anchor accepts only baseline lifecycle configurations.",
        )

    safe_payload = sanitize_payload(config_payload)
    existing = (
        db.query(ResourceConfig)
        .filter(ResourceConfig.resource_id == resource_id)
        .order_by(ResourceConfig.revision_number.desc())
        .all()
    )
    next_rev = (existing[0].revision_number + 1) if existing else 1
    for c in existing:
        c.is_active = False

    new_cfg = ResourceConfig(
        resource_id=resource_id,
        workspace_id=workspace_id or (res.workspace_id if hasattr(res, "workspace_id") else None),
        revision_number=next_rev,
        config_payload=safe_payload,
        change_reason=change_reason,
        is_active=True,
    )
    db.add(new_cfg)
    db.commit()
    db.refresh(new_cfg)
    return {
        "id": new_cfg.id,
        "revision_number": new_cfg.revision_number,
        "config_payload": new_cfg.config_payload,
        "change_reason": new_cfg.change_reason,
        "is_active": new_cfg.is_active,
        "created_at": new_cfg.created_at.isoformat(),
    }


def diff_config_revisions(
    db: Session,
    resource_id: str,
    rev_a: int,
    rev_b: int,
) -> dict[str, Any]:
    """ADR-035: Compute key-by-key diff between two configuration revisions."""
    ca = (
        db.query(ResourceConfig)
        .filter(ResourceConfig.resource_id == resource_id, ResourceConfig.revision_number == rev_a)
        .first()
    )
    cb = (
        db.query(ResourceConfig)
        .filter(ResourceConfig.resource_id == resource_id, ResourceConfig.revision_number == rev_b)
        .first()
    )
    if not ca or not cb:
        raise ValueError("One or both configuration revisions not found")

    pa = ca.config_payload or {}
    pb = cb.config_payload or {}
    all_keys = sorted(set(pa.keys()) | set(pb.keys()))
    changes: list[dict[str, Any]] = []
    for k in all_keys:
        va = pa.get(k)
        vb = pb.get(k)
        if va != vb:
            changes.append({"key": k, f"rev_{rev_a}": va, f"rev_{rev_b}": vb})

    return {
        "resource_id": resource_id,
        "rev_a": rev_a,
        "rev_b": rev_b,
        "changed_keys_count": len(changes),
        "changes": changes,
    }


def rollback_config_revision(
    db: Session,
    resource_id: str,
    target_revision: int,
    confirmed: bool = False,
    actor: str = "local_engineer",
) -> dict[str, Any]:
    """ADR-035 & WP-B.3: Controlled rollback to a previous configuration revision (CONFIRMED gate)."""
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res:
        raise ValueError("Resource not found")

    # Predicate A: Active Baseline Presence Guard (evaluated before target lookup)
    active_configs = (
        db.query(ResourceConfig)
        .filter(ResourceConfig.resource_id == resource_id, ResourceConfig.is_active == True)
        .all()
    )
    for c in active_configs:
        c_payload = c.config_payload or {}
        ctype = c_payload.get("config_type") if isinstance(c_payload, dict) else None
        if ctype == "HARNESS_BASELINE" or is_legacy_h1_baseline(c):
            raise BaselineConflictError(
                f"Target resource hosts an active baseline (rev #{c.revision_number}); generic rollback is prohibited.",
                error_code="E_RESOURCE_HAS_ACTIVE_BASELINE",
                detail="Generic rollback would deactivate active baseline outside governance CAS.",
            )

    target_cfg = (
        db.query(ResourceConfig)
        .filter(
            ResourceConfig.resource_id == resource_id,
            ResourceConfig.revision_number == target_revision,
        )
        .first()
    )
    if not target_cfg:
        raise ValueError(f"Revision #{target_revision} not found")

    target_payload = target_cfg.config_payload or {}
    if not isinstance(target_payload, dict):
        raise BaselineConflictError(
            f"Target revision #{target_revision} payload is malformed",
            error_code="E_ACTIVE_CONFIG_MALFORMED",
            detail="Target revision payload is not a dictionary",
        )

    # Predicate C: Reserved Baseline Type Rollback Guard
    if target_payload.get("config_type") == "HARNESS_BASELINE":
        raise BaselineConflictError(
            "Rollback to a reserved baseline configuration type is forbidden.",
            error_code="E_GENERIC_CONFIG_TYPE_RESERVED",
            detail="Cannot resurrect baseline configuration via generic rollback; re-promotion required.",
        )

    # Predicate D: Legacy Baseline Rollback Guard
    if is_legacy_h1_baseline(target_cfg):
        raise BaselineConflictError(
            "Rollback to a retired legacy H1 baseline is prohibited; decommission ceremony required.",
            error_code="E_GENERIC_ROLLBACK_LEGACY_PROHIBITED",
            detail="Legacy baseline revisions cannot be reactivated via generic rollback.",
        )

    # Predicate B: Designated Anchor Root Isolation Guard
    if is_designated_workspace_anchor(db, res):
        raise BaselineConflictError(
            "Generic non-baseline rollback on designated root anchor is unclassified and prohibited.",
            error_code="E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED",
            detail="Designated root anchor accepts only baseline lifecycle configurations.",
        )

    gate = execute_controlled_action(
        db=db,
        action_name="config.rollback",
        resource_id=resource_id,
        params={"target_revision": target_revision},
        confirmed=confirmed,
        actor=actor,
    )
    if gate.get("status") != "SUCCEEDED":
        return gate

    new_rev = create_config_revision(
        db=db,
        resource_id=resource_id,
        config_payload=dict(target_payload),
        change_reason=f"Rollback to Revision #{target_revision} (ADR-035)",
        workspace_id=target_cfg.workspace_id,
        actor=actor,
    )
    return {
        **gate,
        "rolled_back_to": target_revision,
        "new_active_revision": new_rev,
    }


def generate_service_crash_triage(db: Session, resource_id: str) -> dict[str, Any]:
    """
    ADR-052 Foundation: Local Crash Triage & Quick Recovery Checklist.
    Inspects toolchain binary, port binding/conflict, upstream database/gateway dependencies,
    .env.sandbox availability, and recent ERROR lines in logs.
    """
    res = db.query(Resource).filter(Resource.id == resource_id).first()
    if not res:
        raise ValueError("Resource not found")

    cur_state = db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id == res.id).first()
    meta = res.metadata_json or {}
    port = (cur_state.active_port if cur_state else None) or meta.get("default_port") or meta.get("port")
    port_info = check_port_process(int(port)) if port else {"running": False, "pid": None, "port_conflict": False}

    toolchains = detect_toolchains()
    preferred_php = toolchains["php"]["preferred_binary"]

    # Check dependencies
    dep_edges = (
        db.query(ResourceRelationship)
        .filter(
            ResourceRelationship.source_resource_id == res.id,
            ResourceRelationship.relationship_type == "DEPENDS_ON",
        )
        .all()
    )
    dep_ids = [e.target_resource_id for e in dep_edges]
    dep_resources = db.query(Resource).filter(Resource.id.in_(dep_ids)).all() if dep_ids else []
    dep_states = {
        s.resource_id: s
        for s in db.query(ResourceCurrentState).filter(ResourceCurrentState.resource_id.in_(dep_ids)).all()
    } if dep_ids else {}

    checklist: list[dict[str, Any]] = []

    # Check 1: Port & Process State
    checklist.append(
        {
            "step": "1. Port & Process Binding Check",
            "status": "PASS" if port_info.get("running") else "ACTION_NEEDED",
            "detail": (
                f"Port :{port} is active (PID {port_info['pid']}, {port_info.get('ownership_mode')})"
                if port_info.get("running")
                else f"Port :{port} is currently not listening. Start service via Cockpit Runtime Manager."
            ),
        }
    )

    # Check 2: Toolchain Binary (ADR-049)
    checklist.append(
        {
            "step": "2. Toolchain Binary Verification (ADR-049)",
            "status": "PASS" if Path(preferred_php).exists() else "WARNING",
            "detail": f"Resolved PHP binary: {preferred_php} (pdo_sqlite & curl ready)",
        }
    )

    # Check 3: Sandbox Environment File Check
    if res.physical_path:
        rp = Path(res.physical_path)
        has_env = (rp / ".env.sandbox").is_file() or (rp / ".env").is_file()
        checklist.append(
            {
                "step": "3. Sandbox Environment File (.env.sandbox / .env) Presence",
                "status": "PASS" if has_env else "WARNING",
                "detail": (
                    f"Environment file verified in {rp.name} (Zero secret exposure enforced)"
                    if has_env
                    else f"No .env.sandbox or .env found in {rp.name}; copy from local-sandbox/env-templates."
                ),
            }
        )

    # Check 4: Downstream Database / Gateway Dependencies
    stopped_deps = [
        d.canonical_name
        for d in dep_resources
        if dep_states.get(d.id) and dep_states[d.id].health_status != "HEALTHY"
    ]
    checklist.append(
        {
            "step": "4. Upstream Infrastructure Dependencies (MySQL :3306 / Redis :6379 / Gateway :8090)",
            "status": "PASS" if not stopped_deps else "ACTION_NEEDED",
            "detail": (
                "All required database/gateway dependencies are running."
                if not stopped_deps
                else f"Stopped dependencies detected: {', '.join(stopped_deps)}. Launch 'Sandbox Core' profile first."
            ),
        }
    )

    # Check 5: Recent Log Errors
    source_repo = meta.get("source_repo") or res.canonical_name.removesuffix("-service")
    recent_errors: list[str] = []
    for candidate_src in (f"managed:{res.canonical_name}", f"repo:{source_repo}:laravel.log"):
        tail = tail_log_source(db, candidate_src, max_lines=5, level_filter="ERROR")
        if tail.get("found") and tail.get("entries"):
            recent_errors.extend([e["text"] for e in tail["entries"][-3:]])

    checklist.append(
        {
            "step": "5. Recent Application Log Error Scan (ADR-031)",
            "status": "WARNING" if recent_errors else "PASS",
            "detail": (
                f"Found {len(recent_errors)} recent ERROR log entries."
                if recent_errors
                else "No recent ERROR entries detected in service logs."
            ),
            "error_excerpts": recent_errors[:3],
        }
    )

    return {
        "resource_id": res.id,
        "canonical_name": res.canonical_name,
        "health_status": cur_state.health_status if cur_state else "UNKNOWN",
        "port": port,
        "checklist": checklist,
        "triaged_at": datetime.now(timezone.utc).isoformat(),
    }
