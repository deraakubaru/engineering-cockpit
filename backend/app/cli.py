"""
Local Daemon & CLI Entrypoint for Engineering Cockpit (ADR-055).
Supports:
- python -m app.cli serve [--host 127.0.0.1] [--port 8765] [--reload] [--workers 1]
- python -m app.cli status
- python -m app.cli registry [REPOSITORY|SERVICE|TEST_CONFIG|AI_AGENT]
- python -m app.cli rescan
- python -m app.cli auth show-token
- python -m app.cli auth rotate-token
"""
import argparse
import ipaddress
import sys
import uvicorn
from app.core.config import settings
from app.core.self_health import get_cockpit_self_health
from app.db.models import Workspace
from app.db.session import SessionLocal
from app.main import bootstrap_initial_workspace
from app.api.v1.router import (
    get_engineering_overview,
    get_registry_layer1_summary,
    list_registry_layer2_resources,
)
from app.domains.discovery.scanner import scan_workspace_roots
from app.domains.runtime.manager import get_runtime_profiles_status, run_sandbox_healthcheck
from app.domains.sessions.manager import serialize_session
from app.db.models import EngineeringSession


def _cmd_status() -> None:
    bootstrap_initial_workspace()
    with SessionLocal() as db:
        ws = db.query(Workspace).first()
        ov = get_engineering_overview(db=db)
        reg = get_registry_layer1_summary(workspace_id=None, db=db)
        sh = get_cockpit_self_health()
        print("=" * 72)
        print(" ENGINEERING COCKPIT v0.1 — SYSTEM STATUS (ADR-055)")
        print("=" * 72)
        if ws:
            print(f" Active Workspace : {ws.name} ({ws.root_paths})")
        print(f" Total Resources  : {reg['total_resources']} {reg['by_type']}")
        c = ov["counts"]
        print(f" Git Health       : {c['healthy_repositories']} Healthy / {c['dirty_repositories']} Dirty")
        print(f" Running Services : {c['running_services']} / {c['total_services']} (Listening Dev Ports: {c['listening_dev_ports']})")
        print(f" Open Alerts      : {c['open_alerts']}")
        php_info = ov.get("toolchains", {}).get("php", {})
        print(f" Cockpit RAM      : {sh['cockpit_process']['rss_memory_mb']} MB ({sh['status']})")
        print(f" Preferred PHP    : {php_info.get('preferred_binary')} (Split={php_info.get('split_detected')})")
        print("=" * 72)


def _cmd_registry(resource_type: str | None) -> None:
    bootstrap_initial_workspace()
    with SessionLocal() as db:
        items = list_registry_layer2_resources(
            workspace_id=None,
            category=resource_type,
            registry_status=None,
            search=None,
            db=db,
        )
        print(f"\nFound {len(items)} resources" + (f" of type [{resource_type}]" if resource_type else "") + ":")
        print("-" * 98)
        print(f"{'TYPE':<14} | {'NAME':<32} | {'HEALTH':<10} | {'DETAILS'}")
        print("-" * 98)
        for item in items:
            summary = item.get("state_summary") or {}
            meta = item.get("metadata") or {}
            detail = ""
            if item["resource_type"] == "REPOSITORY":
                counts = summary.get("counts") or {}
                dirty_total = counts.get("total_changes", 0)
                detail = f"branch={summary.get('branch') or '-'} dirty_files={dirty_total}"
            elif item["resource_type"] == "SERVICE":
                detail = f"{meta.get('service_kind') or '-'} port={item.get('active_port') or meta.get('default_port') or '-'}"
            elif item["resource_type"] == "DATABASE":
                detail = f"{meta.get('engine') or '-'} port={item.get('active_port') or meta.get('port') or '-'}"
            elif item["resource_type"] == "ENVIRONMENT":
                detail = f"{meta.get('profile_kind') or '-'}"
            elif item["resource_type"] == "TEST_CONFIG":
                detail = f"runner={meta.get('runner') or '-'}"
            elif item["resource_type"] == "AI_AGENT":
                gov_files = ", ".join(meta.get("governance_files") or [])
                detail = f"docs=[{gov_files}]"
            health = item.get("health_status") or item["registry_status"]
            print(f"{item['resource_type']:<14} | {item['canonical_name']:<32} | {health:<10} | {detail}")
        print("-" * 98)


def _cmd_rescan() -> None:
    bootstrap_initial_workspace()
    with SessionLocal() as db:
        ws = db.query(Workspace).first()
        if not ws:
            print("[ERROR] No workspace found.")
            return
        res = scan_workspace_roots(db, ws, auto_register=False)
        print(f"[OK] Rescan completed for {ws.name}:")
        print(
            f"  Resources Updated/Discovered={res['discovered_or_updated_resources']} "
            f"Repositories={res['repositories_found']} "
            f"NTFS Junctions={len(res.get('ntfs_junctions_detected', []))}"
        )


def _cmd_profiles() -> None:
    bootstrap_initial_workspace()
    with SessionLocal() as db:
        profs = get_runtime_profiles_status(db)
        print("=" * 80)
        print(" SELECTIVE SANDBOX RUNTIME PROFILES (ADR-029)")
        print("=" * 80)
        for p in profs:
            print(
                f" [{p['status']:<7}] {p['id']:<16} (~{p['estimated_ram_mb']} MB) "
                f"ports={p['target_ports']} ({p['running_ports_count']}/{p['total_ports_count']} active)"
            )
        print("=" * 80)


def _cmd_healthcheck() -> None:
    hc = run_sandbox_healthcheck()
    print("=" * 80)
    print(f" SANDBOX HEALTHCHECK MATRIX — Core Ready: {hc['sandbox_ready']}")
    print("=" * 80)
    for k, v in hc["infrastructure"].items():
        print(f"  Infra {k:<20} : running={v['running']} pid={v['pid']} mode={v['ownership_mode']}")
    for s in hc["services"]:
        print(f"  Service :{s['port']} {s['name']:<24} : running={s['running']} http_ok={s['http_ok']}")
    print("=" * 80)


def _cmd_sessions() -> None:
    bootstrap_initial_workspace()
    with SessionLocal() as db:
        sessions = db.query(EngineeringSession).order_by(EngineeringSession.started_at.desc()).all()
        print("=" * 80)
        print(f" CONTEXTUAL ENGINEERING SESSIONS ({len(sessions)})")
        print("=" * 80)
        for s in sessions:
            ser = serialize_session(db, s)
            print(
                f" [{ser['status']}] {ser['session_code']} — {ser['title']} "
                f"(Linked Resources: {len(ser['linked_resources'])}, Agent Reports: {len(ser['agent_prompt_history'])})"
            )
        print("=" * 80)


def _cmd_auth_show_token() -> None:
    from app.core.auth_adapter import local_token_manager
    if not sys.stdout.isatty():
        sys.stderr.write("Error: Local operator token cannot be emitted to non-interactive stream or redirected pipe.\n")
        sys.exit(1)

    try:
        token = local_token_manager.get_or_create_token()
        print("=" * 72)
        print(" ENGINEERING COCKPIT — LOCAL OPERATOR TOKEN")
        print("=" * 72)
        print(f" Token Path : {local_token_manager.token_path.resolve()}")
        print(f" Secret Key : {token}")
        print("-" * 72)
        print(" Use this token in the Frontend 'Operator Key' modal or via HTTP:")
        print(" Authorization: Bearer <Secret Key>")
        print("=" * 72)
    except Exception as exc:
        sys.stderr.write(f"Security / ACL verification failed: {exc}\n")
        sys.exit(1)


def _cmd_auth_rotate_token() -> None:
    from app.core.auth_adapter import local_token_manager
    if not sys.stdout.isatty():
        sys.stderr.write("Error: Token rotation cannot be emitted to non-interactive stream.\n")
        sys.exit(1)

    try:
        new_token = local_token_manager.rotate_token()
        print("=" * 72)
        print(" ENGINEERING COCKPIT — LOCAL OPERATOR TOKEN ROTATED")
        print("=" * 72)
        print(f" Token Path : {local_token_manager.token_path.resolve()}")
        print(f" New Secret : {new_token}")
        print(" Previous token is now invalid.")
        print("=" * 72)
    except Exception as exc:
        sys.stderr.write(f"Security / ACL verification failed: {exc}\n")
        sys.exit(1)


def _validate_serve_params(host: str, workers: int) -> None:
    # 1. Enforce single worker
    if workers != 1:
        sys.stderr.write(
            f"Error: Multi-worker execution (--workers={workers}) is unsupported in LOCAL profile. "
            "LocalAuth requires single-worker execution (--workers=1).\n"
        )
        sys.exit(1)

    # 2. Enforce loopback host
    is_loopback = False
    try:
        ip = ipaddress.ip_address(host)
        is_loopback = ip.is_loopback
    except ValueError:
        if host in ("localhost", "127.0.0.1", "::1"):
            is_loopback = True

    if not is_loopback:
        sys.stderr.write(
            f"Error: Host '{host}' is not a valid loopback interface. "
            "LOCAL profile strictly requires binding to loopback (127.0.0.1, ::1, or localhost).\n"
        )
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Engineering Cockpit Local Daemon & CLI (ADR-055)")
    subparsers = parser.add_subparsers(dest="command")

    serve_p = subparsers.add_parser("serve", help="Start the local FastAPI server")
    serve_p.add_argument("--host", default=settings.host, help="Bind host (default 127.0.0.1)")
    serve_p.add_argument("--port", type=int, default=settings.port, help="Bind port (default 8765)")
    serve_p.add_argument("--workers", type=int, default=1, help="Worker processes (strictly 1 in LOCAL)")
    serve_p.add_argument("--reload", action="store_true", help="Enable hot reload")

    subparsers.add_parser("status", help="Show workspace & self-health summary")

    reg_p = subparsers.add_parser("registry", help="List registered engineering resources")
    reg_p.add_argument("type", nargs="?", default=None, help="Optional filter: REPOSITORY, SERVICE, TEST_CONFIG, AI_AGENT")

    subparsers.add_parser("rescan", help="Trigger a non-destructive Hybrid Refresh scan of C:\\laragon\\www")
    subparsers.add_parser("profiles", help="List Selective Runtime Profiles status (ADR-029)")
    subparsers.add_parser("healthcheck", help="Run native Sandbox TCP + HTTP healthcheck")
    subparsers.add_parser("sessions", help="List Contextual Engineering Sessions (Phase 5)")

    auth_p = subparsers.add_parser("auth", help="Manage Local Operator Authentication credentials")
    auth_subs = auth_p.add_subparsers(dest="auth_action")
    auth_subs.add_parser("show-token", help="Securely display the active local operator token")
    auth_subs.add_parser("rotate-token", help="Generate and harden a new local operator token")

    parser.add_argument("--host", default=settings.host, help="Bind host (when running without subcommand)")
    parser.add_argument("--port", type=int, default=settings.port, help="Bind port (when running without subcommand)")
    parser.add_argument("--workers", type=int, default=1, help="Worker processes (strictly 1 in LOCAL)")
    parser.add_argument("--reload", action="store_true", help="Enable hot reload")

    args = parser.parse_args()

    if args.command == "status":
        _cmd_status()
    elif args.command == "registry":
        _cmd_registry(args.type)
    elif args.command == "rescan":
        _cmd_rescan()
    elif args.command == "profiles":
        _cmd_profiles()
    elif args.command == "healthcheck":
        _cmd_healthcheck()
    elif args.command == "sessions":
        _cmd_sessions()
    elif args.command == "auth":
        if args.auth_action == "show-token":
            _cmd_auth_show_token()
        elif args.auth_action == "rotate-token":
            _cmd_auth_rotate_token()
        else:
            auth_p.print_help()
    else:
        _validate_serve_params(args.host, getattr(args, "workers", 1))
        uvicorn.run("app.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
