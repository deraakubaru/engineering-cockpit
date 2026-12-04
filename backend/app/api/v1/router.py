"""
v1 REST + SSE API: aggregates the domain route modules under /api/v1.

Endpoints live in app/api/v1/routes/<domain>.py, request bodies in schemas.py,
and authentication / RBAC in permissions.py. Modules are included in their
original declaration order so route matching is unchanged.

The names re-exported below keep older imports (`from app.api.v1.router import ...`)
working for the CLI, the auth middleware and the tests.
"""
from fastapi import APIRouter

from app.api.v1.permissions import (  # noqa: F401  (re-exported)
    PERMISSION_BASELINE_CANDIDATE_CREATE,
    PERMISSION_BASELINE_DEACTIVATE,
    PERMISSION_BASELINE_LEGACY_DECOMMISSION,
    PERMISSION_BASELINE_PROMOTE,
    PERMISSION_CONFIG_MUTATE,
    PERMISSION_CONFIG_ROLLBACK,
    RESTRICTED_ROLES,
    ROLE_PERMISSIONS_CATALOG,
    VALID_BASELINE_PERMISSIONS,
    get_authorized_operator,
    get_candidate_operator,
    get_current_actor,
    get_current_user,
    get_deactivate_operator,
    get_decommission_operator,
    get_promote_operator,
    get_transition_operator,
    require_permission,
    require_permissions,
    require_token_operator,
)
from app.api.v1.routes import (
    actions,
    alerts,
    governance,
    graph,
    logs,
    overview,
    quality,
    registry,
    resources,
    runtime,
    sessions,
    system,
    workspaces,
    work_tasks,
    repo_provisioning,
)
from app.api.v1.routes.overview import get_engineering_overview  # noqa: F401  (used by the CLI)
from app.api.v1.routes.registry import (  # noqa: F401  (used by the CLI)
    get_registry_layer1_summary,
    list_registry_layer2_resources,
)
from app.api.v1.routes.runtime import stop_runtime_profile_endpoint  # noqa: F401

router = APIRouter(prefix="/api/v1", tags=["v1"])

for _module in (
    overview,
    workspaces,
    registry,
    resources,
    graph,
    actions,
    alerts,
    sessions,
    system,
    runtime,
    logs,
    quality,
    governance,
    work_tasks,
    repo_provisioning,
):
    router.include_router(_module.router)
