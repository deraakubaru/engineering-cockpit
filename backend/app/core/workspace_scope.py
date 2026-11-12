"""
Centralized Workspace-Resource Resolution Authority (Phase C0.A).
Single backend source of truth for workspace membership and normalized path matching.
"""
from pathlib import Path
from typing import Iterable
from sqlalchemy.orm import Session

from app.db.models import Resource, WorkspaceResource


def normalize_fs_path(path_str: str | None) -> Path | None:
    """Normalize a filesystem path without failing on missing targets."""
    if not path_str:
        return None
    try:
        return Path(path_str).expanduser().resolve()
    except Exception:
        return Path(path_str)


def resolve_workspace_resource_ids(db: Session, workspace_id: str | None) -> set[str]:
    """Return all Resource IDs explicitly linked to a workspace via PRIMARY or SHARED membership."""
    if not workspace_id:
        return set()
    rows = (
        db.query(WorkspaceResource.resource_id)
        .filter(
            WorkspaceResource.workspace_id == workspace_id,
            WorkspaceResource.association_type.in_(("PRIMARY", "SHARED")),
        )
        .all()
    )
    return {row[0] for row in rows}


def get_resource_workspace_map(db: Session) -> dict[str, list[str]]:
    """Return mapping of resource_id -> ordered workspace_ids across WorkspaceResource."""
    rows = db.query(WorkspaceResource.resource_id, WorkspaceResource.workspace_id).all()
    mapping: dict[str, list[str]] = {}
    for resource_id, workspace_id in rows:
        lst = mapping.setdefault(resource_id, [])
        if workspace_id not in lst:
            lst.append(workspace_id)
    return mapping


def _is_path_within(candidate: Path, parent: Path) -> tuple[bool, int]:
    """Check directory-boundary-safe prefix match and return (matched, part_depth)."""
    cand_parts = tuple(p.lower() for p in candidate.parts)
    parent_parts = tuple(p.lower() for p in parent.parts)
    if len(cand_parts) < len(parent_parts):
        return False, 0
    if cand_parts[: len(parent_parts)] == parent_parts:
        return True, len(parent_parts)
    return False, 0


def resolve_resource_by_path(
    db: Session,
    target_path: str | Path,
    resource_types: Iterable[str] | None = None,
    workspace_id: str | None = None,
) -> Resource | None:
    """
    Resolve a filesystem path to its owning Resource using longest normalized path prefix.
    Prevents nested repositories/junctions (e.g. local-sandbox inside web-daily) from
    colliding with parent directories, and respects explicit WorkspaceResource scope.
    """
    norm_target = normalize_fs_path(str(target_path))
    if norm_target is None:
        return None

    query = db.query(Resource).filter(Resource.physical_path.isnot(None))
    if resource_types:
        query = query.filter(Resource.resource_type.in_(list(resource_types)))
    if workspace_id:
        ws_rids = resolve_workspace_resource_ids(db, workspace_id)
        if not ws_rids:
            return None
        query = query.filter(Resource.id.in_(ws_rids))

    best_match: Resource | None = None
    best_depth = -1
    for res in query.all():
        res_path = normalize_fs_path(res.physical_path)
        if res_path is None:
            continue
        matched, depth = _is_path_within(norm_target, res_path)
        if matched and depth > best_depth:
            best_depth = depth
            best_match = res
    return best_match
