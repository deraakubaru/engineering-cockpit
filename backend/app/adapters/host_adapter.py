"""
Host System Resource & Listening Port Inspection Adapter.
Aligned with Blueprint Section 6.5 and ADR-017.
"""
from pathlib import Path
from typing import Any
import psutil


WELL_KNOWN_DEV_PORTS: dict[int, str] = {
    3000: "Node / React Dev Server",
    3306: "MySQL 8.4 Server (Laragon Sandbox DBs)",
    5173: "Vite Frontend Dev Server (vis-frontend / default)",
    5174: "Web Daily Vite Dev Server (web-daily)",
    5175: "Engineering Cockpit Frontend UI",
    5432: "PostgreSQL Server",
    6379: "Redis 5.0 Server (Laragon Sandbox Locks & Cache)",
    8000: "POS Backend API (backend-pos-daily)",
    8001: "Logistic Backend API (backend-logistic-daily)",
    8002: "Marketing Backend API (backend-marketing-daily)",
    8003: "Finance Backend API (backend-finance-daily)",
    8004: "Operational Backend API (backend-operational-daily)",
    8005: "WMS Inbound & Storage API (backend-wms-daily)",
    8006: "IT Daily Backend API (backend-it-daily)",
    8007: "Audit / Accounting Backend API (backend-audit)",
    8008: "RKM Member Backend (rkm_member)",
    8009: "Triwarna Member Backend (member-triwarna-fix)",
    8080: "Go / Gin Service (vis-backend)",
    8090: "Local-Sandbox Mock API Gateway",
    8765: "Engineering Cockpit Backend API",
    1433: "SQL Server 2022",
}

# OS / Remote Desktop background daemons to ignore when scanning generic 3000-9999 range
IGNORED_OS_PROCESSES: set[str] = {
    "svchost.exe",
    "tvnserver.exe",
    "system",
    "lsass.exe",
    "services.exe",
    "wininit.exe",
    "spoolsv.exe",
}


def inspect_host_resources(target_drive: str = "C:\\") -> dict[str, Any]:
    """Read CPU, RAM, and Disk telemetry safely without high overhead."""
    vm = psutil.virtual_memory()
    cpu_pct = psutil.cpu_percent(interval=None)
    disk_path = target_drive if Path(target_drive).exists() else "/"
    disk = psutil.disk_usage(disk_path)

    return {
        "cpu": {
            "percent": round(cpu_pct, 1),
            "physical_cores": psutil.cpu_count(logical=False) or 1,
            "logical_threads": psutil.cpu_count(logical=True) or 1,
        },
        "memory": {
            "total_gb": round(vm.total / (1024**3), 2),
            "available_gb": round(vm.available / (1024**3), 2),
            "used_gb": round((vm.total - vm.available) / (1024**3), 2),
            "percent": round(vm.percent, 1),
        },
        "disk": {
            "mount": disk_path,
            "total_gb": round(disk.total / (1024**3), 2),
            "free_gb": round(disk.free / (1024**3), 2),
            "used_gb": round(disk.used / (1024**3), 2),
            "percent": round(disk.percent, 1),
        },
    }


def inspect_listening_ports() -> list[dict[str, Any]]:
    """
    Inspect active TCP listening ports on localhost/host and map to process names (read-only).
    Never dumps full command-line args to avoid exposing inline credentials (firstofall.html Sec 3.D).
    """
    results: list[dict[str, Any]] = []
    seen_ports: set[int] = set()
    try:
        conns = psutil.net_connections(kind="tcp")
    except Exception:
        return results

    for conn in conns:
        if conn.status != psutil.CONN_LISTEN or not conn.laddr:
            continue
        port = conn.laddr.port
        if port in seen_ports:
            continue
        if port not in WELL_KNOWN_DEV_PORTS and not (3000 <= port <= 9999):
            continue

        seen_ports.add(port)
        pid = conn.pid
        proc_name = "unknown"
        if pid:
            try:
                proc_name = psutil.Process(pid).name()
            except Exception:
                proc_name = "system/restricted"

        if port not in WELL_KNOWN_DEV_PORTS and proc_name.lower() in IGNORED_OS_PROCESSES:
            continue

        results.append(
            {
                "port": port,
                "ip": conn.laddr.ip,
                "pid": pid,
                "process_name": proc_name,
                "known_role": WELL_KNOWN_DEV_PORTS.get(port, "Local Dev Port"),
            }
        )

    results.sort(key=lambda x: x["port"])
    return results

