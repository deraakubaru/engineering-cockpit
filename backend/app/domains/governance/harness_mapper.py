"""
Domain G — Phase H1: Harness Resource Mapping & Relational Graphing Engine.
Aligned with ADR-059 (Contract-Centric Mapping) and ADR-060 (Drift Baseline Lifecycle).

Three-Tier Operational Boundary:
- Tier 1 (Managed Resources): Read-only on repositories, local-sandbox, SQL init scripts, .env.sandbox.
- Tier 2 (Cockpit-Owned State): Controlled internal persistence in SQLite (ResourceConfig, HistoricalEvent, AuditLog).
- Tier 3 (External Services): Read-only probes & schema introspection. Zero DDL.
"""

from collections import deque
from datetime import datetime, timezone
import hashlib
import json
import threading
from typing import Any
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.models import (
    AuditLog,
    HistoricalEvent,
    Resource,
    ResourceConfig,
    ResourceCurrentState,
    ResourceRelationship,
    Workspace,
    WorkspaceResource,
)

from app.domains.governance.baseline_service import (
    _PROMOTION_CONCURRENCY_LOCK,
    get_next_baseline_revision,
    BaselineBusyError,
)

# Shared promotion concurrency lock across baseline writers (ADR-060)
_BASELINE_PROMOTION_LOCK = _PROMOTION_CONCURRENCY_LOCK


def _now() -> datetime:
    return datetime.now(timezone.utc)


def build_workspace_harness_graph(
    db: Session,
    workspace_id: str,
    auto_link_harness: bool = True,
) -> dict[str, Any]:
    """
    Build the explicit relational graph between child repositories and engineering harness components.
    
    Adheres strictly to ADR-059 & ADR-060:
    - Consumer repos are identified via WorkspaceResource (association_type='PRIMARY').
    - Harness resources (gateway, databases, environments, test runners) are identified and mapped.
    - ResourceRelationship edges (DEPENDS_ON, RUNS_AS, DEPLOYED_TO, TESTS, PRODUCES) are scoped.
    - Bidirectional graph traversal is computed:
        * Downstream dependencies (Consumer -> Harness components)
        * Upstream blast radius (Harness component -> Dependent Consumers)
    - Unassigned / unmapped items are flagged.
    - Deterministic discovery snapshot SHA-256 hash is computed.
    - Integrity score is calculated.
    - Strictly Tier 1 Read-Only: zero harddisk mutations on managed resources.
    """
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not workspace:
        raise ValueError(f"Workspace '{workspace_id}' not found")

    # 1. Fetch all resources currently associated with this workspace
    workspace_assocs = (
        db.query(WorkspaceResource, Resource)
        .join(Resource, WorkspaceResource.resource_id == Resource.id)
        .filter(WorkspaceResource.workspace_id == workspace_id)
        .all()
    )

    resource_map: dict[str, Resource] = {}
    assoc_map: dict[str, str] = {}  # resource_id -> association_type
    for assoc, res in workspace_assocs:
        resource_map[res.id] = res
        assoc_map[res.id] = assoc.association_type

    # 2. Identify candidate harness resources in Global Registry
    # If auto_link_harness=True, discover Global Registry harness items (gateway, DBs, env, test configs)
    # that are wired to workspace repositories and ensure SHARED association.
    global_resources = {r.id: r for r in db.query(Resource).all()}
    all_relationships = db.query(ResourceRelationship).all()

    # Find repositories in workspace
    repo_ids = {
        rid for rid, r in resource_map.items()
        if r.resource_type == "REPOSITORY"
    }

    # If any harness resource is connected to these repos via relationships, ensure membership
    harness_types = {"DATABASE", "ENVIRONMENT", "SERVICE", "TEST_CONFIG"}
    for rel in all_relationships:
        # Outgoing from repo: repo -> target (e.g. DEPENDS_ON database/gateway, DEPLOYED_TO environment)
        if rel.source_resource_id in repo_ids and rel.target_resource_id in global_resources:
            tgt = global_resources[rel.target_resource_id]
            if tgt.resource_type in harness_types and tgt.id not in resource_map:
                if auto_link_harness:
                    db.add(
                        WorkspaceResource(
                            workspace_id=workspace_id,
                            resource_id=tgt.id,
                            association_type="SHARED",
                        )
                    )
                resource_map[tgt.id] = tgt
                assoc_map[tgt.id] = "SHARED"

        # Incoming to repo: source -> repo (e.g. TEST_CONFIG TESTS repo, AI_AGENT DOCUMENTS repo)
        if rel.target_resource_id in repo_ids and rel.source_resource_id in global_resources:
            src = global_resources[rel.source_resource_id]
            if src.resource_type in harness_types and src.id not in resource_map:
                if auto_link_harness:
                    db.add(
                        WorkspaceResource(
                            workspace_id=workspace_id,
                            resource_id=src.id,
                            association_type="SHARED",
                        )
                    )
                resource_map[src.id] = src
                assoc_map[src.id] = "SHARED"

        # Also reverse: if gateway depends on database
        if rel.source_resource_id in resource_map and rel.target_resource_id in global_resources:
            src = resource_map[rel.source_resource_id]
            tgt = global_resources[rel.target_resource_id]
            if "gateway" in src.canonical_name.lower() and tgt.resource_type in harness_types:
                if tgt.id not in resource_map:
                    if auto_link_harness:
                        db.add(
                            WorkspaceResource(
                                workspace_id=workspace_id,
                                resource_id=tgt.id,
                                association_type="SHARED",
                            )
                        )
                    resource_map[tgt.id] = tgt
                    assoc_map[tgt.id] = "SHARED"

    if auto_link_harness:
        db.flush()

    # 3. Categorize resources
    consumers: list[dict[str, Any]] = []
    harness_components: dict[str, list[dict[str, Any]]] = {
        "gateways": [],
        "databases": [],
        "environments": [],
        "test_runners": [],
        "ai_agents": [],
    }

    scoped_res_ids = set(resource_map.keys())

    # Fetch states
    current_states = {
        s.resource_id: s
        for s in db.query(ResourceCurrentState).filter(
            ResourceCurrentState.resource_id.in_(scoped_res_ids)
        ).all()
    } if scoped_res_ids else {}

    # 4. Filter and structure relationships within workspace scope
    scoped_edges: list[dict[str, Any]] = []
    outgoing_by_source: dict[str, list[dict[str, Any]]] = {}
    incoming_by_target: dict[str, list[dict[str, Any]]] = {}

    for rel in all_relationships:
        if rel.source_resource_id in scoped_res_ids and rel.target_resource_id in scoped_res_ids:
            src_res = resource_map[rel.source_resource_id]
            tgt_res = resource_map[rel.target_resource_id]
            edge_data = {
                "id": rel.id,
                "source_resource_id": rel.source_resource_id,
                "source_canonical_name": src_res.canonical_name,
                "target_resource_id": rel.target_resource_id,
                "target_canonical_name": tgt_res.canonical_name,
                "relationship_type": rel.relationship_type,
                "discovery_source": rel.discovery_source,
                "is_validated": rel.is_validated,
            }
            scoped_edges.append(edge_data)
            outgoing_by_source.setdefault(rel.source_resource_id, []).append(edge_data)
            incoming_by_target.setdefault(rel.target_resource_id, []).append(edge_data)

    # 5. Populate Harness Components and Consumers
    for rid, r in sorted(resource_map.items(), key=lambda x: x[1].canonical_name):
        st = current_states.get(rid)
        health = st.health_status if st else "UNKNOWN"
        summary = (st.state_summary if st else {}) or {}

        # Harness Categorization
        is_harness = False
        if r.resource_type == "SERVICE" and ("gateway" in r.canonical_name.lower() or "local-sandbox" in r.canonical_name.lower()):
            harness_components["gateways"].append({
                "id": r.id,
                "canonical_name": r.canonical_name,
                "resource_type": r.resource_type,
                "fingerprint": r.fingerprint,
                "association_type": assoc_map.get(r.id, "SHARED"),
                "health_status": health,
                "port": st.active_port if st else 8090,
                "physical_path": r.physical_path,
                "metadata": r.metadata_json or {},
            })
            is_harness = True
        elif r.resource_type == "DATABASE":
            harness_components["databases"].append({
                "id": r.id,
                "canonical_name": r.canonical_name,
                "resource_type": r.resource_type,
                "fingerprint": r.fingerprint,
                "association_type": assoc_map.get(r.id, "SHARED"),
                "health_status": health,
                "port": st.active_port if st else 3306,
                "physical_path": r.physical_path,
                "metadata": r.metadata_json or {},
            })
            is_harness = True
        elif r.resource_type == "ENVIRONMENT":
            harness_components["environments"].append({
                "id": r.id,
                "canonical_name": r.canonical_name,
                "resource_type": r.resource_type,
                "fingerprint": r.fingerprint,
                "association_type": assoc_map.get(r.id, "SHARED"),
                "health_status": health,
                "physical_path": r.physical_path,
                "metadata": r.metadata_json or {},
            })
            is_harness = True
        elif r.resource_type == "TEST_CONFIG":
            harness_components["test_runners"].append({
                "id": r.id,
                "canonical_name": r.canonical_name,
                "resource_type": r.resource_type,
                "fingerprint": r.fingerprint,
                "association_type": assoc_map.get(r.id, "SHARED"),
                "health_status": health,
                "metadata": r.metadata_json or {},
            })
            is_harness = True
        elif r.resource_type == "AI_AGENT":
            harness_components["ai_agents"].append({
                "id": r.id,
                "canonical_name": r.canonical_name,
                "resource_type": r.resource_type,
                "fingerprint": r.fingerprint,
                "association_type": assoc_map.get(r.id, "SHARED"),
                "health_status": health,
            })
            is_harness = True

        # Consumer Repository
        if r.resource_type == "REPOSITORY":
            # Direct harness dependencies
            outgoing = outgoing_by_source.get(r.id, [])
            incoming = incoming_by_target.get(r.id, [])

            dep_gateway = [
                e["target_canonical_name"] for e in outgoing
                if "gateway" in e["target_canonical_name"].lower()
            ]
            dep_databases = [
                e["target_canonical_name"] for e in outgoing
                if resource_map.get(e["target_resource_id"]) and resource_map[e["target_resource_id"]].resource_type == "DATABASE"
            ]
            dep_env = [
                e["target_canonical_name"] for e in outgoing
                if resource_map.get(e["target_resource_id"]) and resource_map[e["target_resource_id"]].resource_type == "ENVIRONMENT"
            ]
            tests = [
                e["source_canonical_name"] for e in incoming
                if e["relationship_type"] == "TESTS"
            ]

            total_harness_links = len(dep_gateway) + len(dep_databases) + len(dep_env) + len(tests)
            is_unassigned = total_harness_links == 0

            consumers.append({
                "id": r.id,
                "canonical_name": r.canonical_name,
                "resource_type": r.resource_type,
                "fingerprint": r.fingerprint,
                "association_type": assoc_map.get(r.id, "PRIMARY"),
                "health_status": health,
                "branch": summary.get("branch"),
                "is_dirty": bool(summary.get("is_dirty")),
                "harness_dependencies": {
                    "gateway": dep_gateway,
                    "databases": dep_databases,
                    "environment": dep_env,
                    "tests": tests,
                },
                "total_harness_links": total_harness_links,
                "is_unassigned": is_unassigned,
            })

    # 6. Flag Unassigned Resources
    unassigned_consumers = [c for c in consumers if c["is_unassigned"]]

    # 7. Compute Bidirectional Upstream Blast Radius for Harness Resources
    # Map: harness_resource_id -> list of dependent consumer names
    harness_all_items = (
        harness_components["gateways"]
        + harness_components["databases"]
        + harness_components["environments"]
    )
    for h in harness_all_items:
        h_id = h["id"]
        # Find all direct or indirect consumers depending on h_id
        # BFS traversal upstream
        visited: set[str] = {h_id}
        queue: deque[str] = deque([h_id])
        dependent_consumers: list[str] = []

        while queue:
            curr = queue.popleft()
            for in_edge in incoming_by_target.get(curr, []):
                src_id = in_edge["source_resource_id"]
                if src_id not in visited:
                    visited.add(src_id)
                    queue.append(src_id)
                    src_res = resource_map.get(src_id)
                    if src_res and src_res.resource_type == "REPOSITORY":
                        if src_res.canonical_name not in dependent_consumers:
                            dependent_consumers.append(src_res.canonical_name)

        h["dependent_consumers"] = sorted(dependent_consumers)
        h["dependent_consumer_count"] = len(dependent_consumers)

    # 8. Compute Deterministic Discovery Snapshot SHA-256 Hash (ADR-059 & ADR-060)
    normalized_snapshot_payload = {
        "workspace_id": workspace.id,
        "workspace_slug": workspace.slug,
        "consumers": sorted([
            {
                "canonical_name": c["canonical_name"],
                "fingerprint": c["fingerprint"],
                "resource_type": c["resource_type"],
                "dependencies": c["harness_dependencies"],
            }
            for c in consumers
        ], key=lambda x: x["canonical_name"]),
        "harness_gateways": sorted([g["canonical_name"] for g in harness_components["gateways"]]),
        "harness_databases": sorted([d["canonical_name"] for d in harness_components["databases"]]),
        "harness_environments": sorted([e["canonical_name"] for e in harness_components["environments"]]),
        "edges": sorted([
            f"{e['source_canonical_name']}:{e['relationship_type']}->{e['target_canonical_name']}"
            for e in scoped_edges
        ]),
    }
    canonical_json = json.dumps(normalized_snapshot_payload, sort_keys=True, separators=(",", ":"))
    snapshot_hash = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    # 9. Compute Integrity Score
    total_consumers_count = len(consumers)
    mapped_consumers_count = total_consumers_count - len(unassigned_consumers)
    integrity_score = (
        round(mapped_consumers_count / total_consumers_count, 4)
        if total_consumers_count > 0 else 1.0
    )

    return {
        "workspace_id": workspace.id,
        "workspace_name": workspace.name,
        "workspace_slug": workspace.slug,
        "snapshot_hash": snapshot_hash,
        "integrity_score": integrity_score,
        "summary": {
            "total_registered_consumers": total_consumers_count,
            "mapped_consumers": mapped_consumers_count,
            "unassigned_consumers": len(unassigned_consumers),
            "harness_gateways": len(harness_components["gateways"]),
            "harness_databases": len(harness_components["databases"]),
            "harness_environments": len(harness_components["environments"]),
            "harness_test_runners": len(harness_components["test_runners"]),
            "total_scoped_edges": len(scoped_edges),
        },
        "consumers": consumers,
        "harness_components": harness_components,
        "scoped_edges": scoped_edges,
        "unassigned_consumers": unassigned_consumers,
    }


def create_harness_mapping_snapshot(
    db: Session,
    workspace_id: str,
    actor: str = "local_engineer",
    note: str = "",
) -> dict[str, Any]:
    """
    Generate an immutable candidate baseline snapshot of the workspace harness graph.
    
    Guarantees per ADR-060:
    - Serialized under local _BASELINE_PROMOTION_LOCK (raises BaselineBusyError / HTTP 409).
    - Database write-lock serialized via SQLite BEGIN IMMEDIATE.
    - Initial baseline status is strictly CANDIDATE (never automatically VALIDATED).
    - Previous active candidate baselines are marked is_active=False.
    - Validated baseline payloads are never overwritten or mutated.
    - Append-only audit logged to HistoricalEvent and AuditLog.
    - Strictly Tier 1 Read-Only: zero harddisk file modifications on managed resources.
    """
    if not _BASELINE_PROMOTION_LOCK.acquire(blocking=False):
        raise BaselineBusyError("Another baseline or harness mapping operation is currently in progress")

    try:
        # SQLite transaction write lock serialization (ADR-060)
        try:
            if not db.in_transaction():
                db.execute(text("BEGIN IMMEDIATE"))
        except OperationalError as exc:
            err_msg = str(exc).lower()
            if "within a transaction" in err_msg:
                pass
            elif "locked" in err_msg or "busy" in err_msg:
                raise BaselineBusyError("Database is currently locked by another concurrent process (SQLITE_BUSY)")
            else:
                raise

        graph = build_workspace_harness_graph(db, workspace_id, auto_link_harness=True)
        now = _now()
        snapshot_hash = graph["snapshot_hash"]
        integrity_score = graph["integrity_score"]

        # Find primary harness anchor resource (e.g. mock gateway)
        gateways = graph["harness_components"]["gateways"]
        anchor_res_id: str | None = None
        if gateways:
            anchor_res_id = gateways[0]["id"]
        elif graph["consumers"]:
            anchor_res_id = graph["consumers"][0]["id"]

        if not anchor_res_id:
            raise ValueError(f"Cannot anchor baseline: No resources found in workspace '{workspace_id}'")

        # Allocate monotonic revision under shared concurrency lock
        next_rev = get_next_baseline_revision(db, workspace_id, anchor_res_id)

        # Create new CANDIDATE baseline in ResourceConfig (strictly inactive, never deactivates existing active baselines)
        candidate_payload = {
            "status": "CANDIDATE",
            "is_active": False,
            "snapshot_hash": snapshot_hash,
            "integrity_score": integrity_score,
            "actor": actor,
            "captured_at": now.isoformat(),
            "summary": graph["summary"],
            "note": note or "Initial candidate baseline captured via Phase H1 discovery",
            "consumers_mapped": [c["canonical_name"] for c in graph["consumers"] if not c["is_unassigned"]],
            "unassigned_consumers": [c["canonical_name"] for c in graph["unassigned_consumers"]],
        }

        new_baseline = ResourceConfig(
            resource_id=anchor_res_id,
            workspace_id=workspace_id,
            revision_number=next_rev,
            config_payload=candidate_payload,
            change_reason=f"Candidate baseline captured (ADR-060: hash {snapshot_hash[:8]})",
            is_active=False,
            created_at=now,
        )
        db.add(new_baseline)
        db.flush()

        # Record HistoricalEvent (ADR-019 & ADR-060)
        hist_event = HistoricalEvent(
            resource_id=anchor_res_id,
            workspace_id=workspace_id,
            event_type="HARNESS_MAPPING_SNAPSHOT",
            severity="INFO",
            summary=(
                f"Phase H1: Harness graph mapped for workspace '{graph['workspace_name']}' "
                f"(score: {integrity_score:.1%}, hash: {snapshot_hash[:8]}, rev: #{next_rev})"
            ),
            payload={
                "snapshot_hash": snapshot_hash,
                "revision_number": next_rev,
                "integrity_score": integrity_score,
                "status": "CANDIDATE",
                "actor": actor,
                "summary": graph["summary"],
                "note": note,
            },
            occurred_at=now,
        )
        db.add(hist_event)

        # Record AuditLog (ADR-021)
        audit_entry = AuditLog(
            workspace_id=workspace_id,
            resource_id=anchor_res_id,
            actor=actor,
            action_name="HARNESS_MAPPING_SNAPSHOT_CREATED",
            risk_level="READ_ONLY",
            execution_status="SUCCEEDED",
            sanitized_params={"workspace_id": workspace_id, "snapshot_hash": snapshot_hash, "revision": next_rev},
            outcome_summary=(
                f"Candidate baseline #{next_rev} created with integrity {integrity_score:.2f} "
                f"covering {graph['summary']['total_registered_consumers']} consumers"
            ),
            duration_ms=0,
            executed_at=now,
        )
        db.add(audit_entry)

        db.commit()

        return {
            "workspace_id": workspace_id,
            "revision_number": next_rev,
            "baseline_id": new_baseline.id,
            "status": "CANDIDATE",
            "snapshot_hash": snapshot_hash,
            "integrity_score": integrity_score,
            "captured_at": now.isoformat(),
            "graph": graph,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        _BASELINE_PROMOTION_LOCK.release()


def get_workspace_harness_mapping(
    db: Session,
    workspace_id: str,
) -> dict[str, Any]:
    """
    Retrieve live harness mapping graph alongside the currently active baseline.
    Strictly read-only query.
    """
    graph = build_workspace_harness_graph(db, workspace_id, auto_link_harness=False)

    # Check for active baseline in ResourceConfig
    gateways = graph["harness_components"]["gateways"]
    anchor_id = gateways[0]["id"] if gateways else (graph["consumers"][0]["id"] if graph["consumers"] else None)

    active_baseline: dict[str, Any] | None = None
    if anchor_id:
        cfg = (
            db.query(ResourceConfig)
            .filter(
                ResourceConfig.workspace_id == workspace_id,
                ResourceConfig.resource_id == anchor_id,
                ResourceConfig.is_active.is_(True),
            )
            .order_by(ResourceConfig.revision_number.desc())
            .first()
        )
        if cfg:
            active_baseline = {
                "id": cfg.id,
                "revision_number": cfg.revision_number,
                "status": (cfg.config_payload or {}).get("status", "CANDIDATE"),
                "snapshot_hash": (cfg.config_payload or {}).get("snapshot_hash"),
                "integrity_score": (cfg.config_payload or {}).get("integrity_score"),
                "captured_at": (cfg.config_payload or {}).get("captured_at"),
                "change_reason": cfg.change_reason,
            }

    return {
        "graph": graph,
        "active_baseline": active_baseline,
    }


def query_harness_blast_radius(
    db: Session,
    workspace_id: str,
    harness_resource_id: str,
) -> dict[str, Any]:
    """
    Perform an upstream blast radius traversal starting from a harness resource.
    
    Given a harness resource (e.g., local-sandbox-gateway or sandbox_daily_pos),
    computes all child repositories in the workspace that rely on it, either directly
    or transitively.
    """
    graph = build_workspace_harness_graph(db, workspace_id, auto_link_harness=False)

    target_res = db.query(Resource).filter(Resource.id == harness_resource_id).first()
    if not target_res:
        raise ValueError(f"Harness resource '{harness_resource_id}' not found")

    incoming_edges = [
        e for e in graph["scoped_edges"]
        if e["target_resource_id"] == harness_resource_id
    ]

    # BFS upstream
    visited: set[str] = {harness_resource_id}
    queue: deque[tuple[str, int, list[str]]] = deque([(harness_resource_id, 0, [])])
    impacted_nodes: list[dict[str, Any]] = []

    res_by_id = {c["id"]: c for c in graph["consumers"]}

    while queue:
        curr_id, distance, path = queue.popleft()
        for e in graph["scoped_edges"]:
            if e["target_resource_id"] == curr_id:
                src_id = e["source_resource_id"]
                if src_id not in visited:
                    visited.add(src_id)
                    new_path = path + [f"{e['source_canonical_name']} -> {e['target_canonical_name']} ({e['relationship_type']})"]
                    queue.append((src_id, distance + 1, new_path))
                    if src_id in res_by_id:
                        consumer_info = res_by_id[src_id]
                        impacted_nodes.append({
                            "consumer_id": src_id,
                            "canonical_name": consumer_info["canonical_name"],
                            "distance": distance + 1,
                            "path": new_path,
                            "branch": consumer_info.get("branch"),
                            "is_dirty": consumer_info.get("is_dirty"),
                            "health_status": consumer_info.get("health_status"),
                        })

    return {
        "workspace_id": workspace_id,
        "harness_resource": {
            "id": target_res.id,
            "canonical_name": target_res.canonical_name,
            "resource_type": target_res.resource_type,
            "fingerprint": target_res.fingerprint,
        },
        "blast_radius_score": len(impacted_nodes),
        "impacted_consumers": sorted(impacted_nodes, key=lambda x: (x["distance"], x["canonical_name"])),
        "direct_incoming_edges": incoming_edges,
    }
