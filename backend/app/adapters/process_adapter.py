"""
Toolchain Binary Resolver & Process Ownership Adapter.
Aligned with ADR-029 (Managed vs Observed Process Ownership, Orphan Re-attachment)
and ADR-049 (Explicit Toolchain Binary Resolution).
Specifically resolves the Laragon PHP binary vs Windows PATH PHP split found in C:\\laragon\\www\\.
"""
import json
import subprocess
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import psutil

from app.core.config import settings

# In-memory cache backed by persistent ledger at .cockpit_data/managed_processes.json
# Maps str(pid) -> {"pid": int, "create_time": float, "resource_id": str, "port": int, "started_at": str, "log_file": str}
_MANAGED_PIDS_CACHE: dict[int, dict[str, Any]] = {}
_CACHE_LOADED = False


def _ledger_path() -> Path:
    return settings.data_dir / "managed_processes.json"


# Entries dropped while loading the ledger (process gone, or PID reused). Drained by pop_vanished_services().
_VANISHED: list[dict[str, Any]] = []


def pop_vanished_services() -> list[dict[str, Any]]:
    """Return and clear the managed entries that disappeared since the last call."""
    global _VANISHED
    _load_managed_ledger()
    out, _VANISHED = _VANISHED, []
    return out


def _load_managed_ledger() -> dict[int, dict[str, Any]]:
    """
    ADR-029 & Blueprint 6.3: Re-attach to Cockpit-spawned processes across Cockpit restarts
    by verifying both PID and OS process creation timestamp (preventing PID reuse false positives).
    """
    global _CACHE_LOADED, _MANAGED_PIDS_CACHE, _VANISHED
    path = _ledger_path()
    valid_entries: dict[int, dict[str, Any]] = {}
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            for pid_str, info in raw.items():
                pid = int(pid_str)
                alive_same = False
                if psutil.pid_exists(pid):
                    try:
                        p = psutil.Process(pid)
                        recorded_ct = float(info.get("create_time", 0.0))
                        alive_same = recorded_ct == 0.0 or abs(p.create_time() - recorded_ct) < 2.0
                    except Exception:
                        alive_same = False
                if alive_same:
                    valid_entries[pid] = info
                else:
                    _VANISHED.append({"pid": pid, **info})
        except Exception:
            pass
    _MANAGED_PIDS_CACHE = valid_entries
    _CACHE_LOADED = True
    if path.exists() and any(v.get("pid") not in valid_entries for v in _VANISHED):
        # Persist the cleanup so a vanished entry is reported once, not on every load.
        _save_managed_ledger()
    return _MANAGED_PIDS_CACHE


def _save_managed_ledger() -> None:
    path = _ledger_path()
    serializable = {str(k): v for k, v in _MANAGED_PIDS_CACHE.items()}
    try:
        path.write_text(json.dumps(serializable, indent=2), encoding="utf-8")
    except Exception:
        pass


def register_managed_pid(
    pid: int,
    resource_id: str | None = None,
    port: int | None = None,
    command_summary: str = "",
    log_file: str | None = None,
) -> dict[str, Any]:
    """Mark a process ID (and any child processes bound to its port) as owned/spawned by Engineering Cockpit."""
    _load_managed_ledger()
    create_time = 0.0
    try:
        create_time = psutil.Process(pid).create_time()
    except Exception:
        pass
    entry = {
        "pid": pid,
        "create_time": create_time,
        "resource_id": resource_id,
        "port": port,
        "command_summary": command_summary,
        "log_file": log_file,
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    _MANAGED_PIDS_CACHE[pid] = entry
    _save_managed_ledger()
    return entry


def unregister_managed_pid(pid: int) -> None:
    _load_managed_ledger()
    if pid in _MANAGED_PIDS_CACHE:
        del _MANAGED_PIDS_CACHE[pid]
        _save_managed_ledger()


def list_managed_processes() -> list[dict[str, Any]]:
    """Return all currently alive processes spawned and managed by Engineering Cockpit."""
    ledger = _load_managed_ledger()
    return list(ledger.values())


def get_process_ownership_mode(pid: int | None) -> str:
    """
    ADR-029 & Blueprint Section 9:
    Distinguish Managed Processes (spawned by Cockpit, or children of a Cockpit-spawned process)
    from Observed External Processes.
    """
    if pid is None:
        return "UNMANAGED"
    ledger = _load_managed_ledger()
    if pid in ledger:
        return "MANAGED"
    # Also check if parent process is in ledger (e.g. php artisan serve spawning php -S child)
    try:
        proc = psutil.Process(pid)
        for parent in proc.parents():
            if parent.pid in ledger:
                return "MANAGED"
    except Exception:
        pass
    return "OBSERVED_EXTERNAL"


def detect_toolchains() -> dict[str, Any]:
    """
    Inspect local development toolchains and resolve the Laragon PHP binary split
    documented in the C:\\laragon\\www\\ Discovery Audit (ADR-049).
    """
    laragon_php_candidates = sorted(
        Path("C:/laragon/bin/php").glob("php-*/php.exe"),
        reverse=True,
    ) if Path("C:/laragon/bin/php").exists() else []

    preferred_php = (
        str(laragon_php_candidates[0])
        if laragon_php_candidates
        else (shutil.which("php") or "php")
    )
    system_php = shutil.which("php")

    mysql_bin = "C:/laragon/bin/mysql/mysql-8.4.3-winx64/bin/mysqld.exe"
    redis_bin = "C:/laragon/bin/redis/redis-x64-5.0.14.1/redis-server.exe"

    return {
        "php": {
            "preferred_binary": preferred_php,
            "system_path_binary": system_php,
            "laragon_binaries_found": [str(p) for p in laragon_php_candidates],
            "split_detected": bool(
                laragon_php_candidates
                and system_php
                and Path(system_php).resolve() != laragon_php_candidates[0].resolve()
            ),
            "note": (
                "Using Laragon PHP binary with pdo_sqlite, curl & pdo_mysql support"
                if laragon_php_candidates
                else "Using default PATH php binary"
            ),
        },
        "mysql": {"binary": mysql_bin if Path(mysql_bin).exists() else shutil.which("mysqld")},
        "redis": {"binary": redis_bin if Path(redis_bin).exists() else shutil.which("redis-server")},
        "node": {"binary": shutil.which("node")},
        "npm": {"binary": shutil.which("npm")},
        "go": {"binary": shutil.which("go")},
        "python": {"binary": shutil.which("python")},
        "git": {"binary": shutil.which("git")},
    }


def _resolve_ownership_from_ledger(pid: int | None, ledger: dict[int, dict[str, Any]]) -> str:
    """Resolve MANAGED vs OBSERVED_EXTERNAL using a preloaded managed-process ledger."""
    if pid is None:
        return "UNMANAGED"
    if not ledger:
        return "OBSERVED_EXTERNAL"
    if pid in ledger:
        return "MANAGED"
    # Traverse up to 3 ancestor levels via ppid() instead of expensive full-tree parents()
    try:
        cur_pid: int | None = pid
        for _ in range(3):
            if not cur_pid or cur_pid <= 4:
                break
            cur_pid = psutil.Process(cur_pid).ppid()
            if cur_pid in ledger:
                return "MANAGED"
    except Exception:
        pass
    return "OBSERVED_EXTERNAL"


def snapshot_listening_ports_by_port(
    target_ports: set[int] | None = None,
) -> dict[int, dict[str, Any]]:
    """
    Phase B2 Optimization (ADR-029 & Core i3 Guard):
    Perform ONE psutil.net_connections(kind="tcp") scan and ONE ledger load,
    inspecting Process metadata only for relevant target_ports (skipping OS system ports).
    """
    ledger = _load_managed_ledger()
    by_port: dict[int, dict[str, Any]] = {}
    proc_cache: dict[int, tuple[str | None, float, float, str]] = {}
    try:
        conns = psutil.net_connections(kind="tcp")
    except Exception:
        return by_port

    for conn in conns:
        if conn.status != psutil.CONN_LISTEN or not conn.laddr:
            continue
        port = int(conn.laddr.port)
        if target_ports is not None and port not in target_ports:
            continue
        if port in by_port:
            continue
        pid = conn.pid
        proc_name = None
        mem_mb = 0.0
        cpu_pct = 0.0
        ownership = "UNMANAGED"
        if pid:
            cached = proc_cache.get(pid)
            if cached is not None:
                proc_name, mem_mb, cpu_pct, ownership = cached
            else:
                try:
                    p = psutil.Process(pid)
                    proc_name = p.name()
                    mem_mb = round(p.memory_info().rss / (1024 * 1024), 2)
                    cpu_pct = round(p.cpu_percent(interval=None), 1)
                except Exception:
                    pass
                ownership = _resolve_ownership_from_ledger(pid, ledger)
                proc_cache[pid] = (proc_name, mem_mb, cpu_pct, ownership)
        by_port[port] = {
            "running": True,
            "port": port,
            "pid": pid,
            "process_name": proc_name,
            "memory_mb": mem_mb,
            "cpu_percent": cpu_pct,
            "ownership_mode": ownership,
        }
    return by_port


def check_port_process(
    port: int,
    expected_process_hint: str | None = None,
    ports_snapshot: dict[int, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Check if a specific TCP port is currently bound and return process, ownership,
    and port conflict diagnostics (ADR-029). Reuses batch ports_snapshot when provided.
    """
    target_port = int(port)
    snap = (
        ports_snapshot
        if ports_snapshot is not None
        else snapshot_listening_ports_by_port(target_ports={target_port})
    )
    hit = snap.get(target_port)
    if hit:
        proc_name = hit.get("process_name")
        conflict = False
        if expected_process_hint and proc_name:
            conflict = expected_process_hint.lower() not in proc_name.lower()
        return {
            **hit,
            "port_conflict": conflict,
        }
    return {
        "running": False,
        "port": port,
        "pid": None,
        "process_name": None,
        "memory_mb": 0.0,
        "cpu_percent": 0.0,
        "ownership_mode": "UNMANAGED",
        "port_conflict": False,
    }


def terminate_process_tree(pid: int) -> bool:
    """Safely terminate a process and its child processes on Windows."""
    try:
        parent = psutil.Process(pid)
        children = parent.children(recursive=True)
        for child in children:
            try:
                child.terminate()
            except Exception:
                pass
        parent.terminate()
        _, alive = psutil.wait_procs([parent, *children], timeout=3.0)
        for p in alive:
            try:
                p.kill()
            except Exception:
                pass
        unregister_managed_pid(pid)
        return True
    except psutil.NoSuchProcess:
        unregister_managed_pid(pid)
        return True
    except Exception:
        return False
