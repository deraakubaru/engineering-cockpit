"""Authentication principal resolution and the RBAC permission catalog (ADR-060)."""

from typing import Any
from fastapi import Depends, HTTPException, Request

from app.domains.governance.baseline_service import (
    BaselineConflictError,
)


# ===========================================================================
# Phase H2.5-C & H2.5-D.1-A: Controlled Baseline Lifecycle Endpoints (ADR-059 & ADR-060)
# ===========================================================================

# Canonical operation-specific baseline permissions (H2.5-D.1-A & H2.5-D.1-A.3)
PERMISSION_BASELINE_CANDIDATE_CREATE = "baseline:candidate:create"
PERMISSION_BASELINE_PROMOTE = "baseline:promote"
PERMISSION_BASELINE_DEACTIVATE = "baseline:deactivate"
PERMISSION_BASELINE_LEGACY_DECOMMISSION = "baseline:legacy:decommission"

# Generic configuration revision permissions (H2.5-D.2.3.15 §4.2)
PERMISSION_CONFIG_MUTATE = "config:mutate"
PERMISSION_CONFIG_ROLLBACK = "config:rollback"

# Canonical vocabulary of valid permissions (Phase H2.5-D.1-A.3 + D.2.3.15)
VALID_BASELINE_PERMISSIONS: set[str] = {
    PERMISSION_BASELINE_CANDIDATE_CREATE,
    PERMISSION_BASELINE_PROMOTE,
    PERMISSION_BASELINE_DEACTIVATE,
    PERMISSION_BASELINE_LEGACY_DECOMMISSION,
    PERMISSION_CONFIG_MUTATE,
    PERMISSION_CONFIG_ROLLBACK,
}

# Restricted roles that are strictly prohibited from exercising baseline mutation permissions
RESTRICTED_ROLES: set[str] = {"viewer", "guest"}

# Canonical role-to-permission mapping enforcing explicit positive authorization (H2.5-D.1-A.3)
# 'operator' is the role of the single local token holder, so it must be able to run the
# full legacy decommission ceremony as well.
ROLE_PERMISSIONS_CATALOG: dict[str, set[str]] = {
    "operator": {
        PERMISSION_BASELINE_CANDIDATE_CREATE,
        PERMISSION_BASELINE_PROMOTE,
        PERMISSION_BASELINE_DEACTIVATE,
        PERMISSION_BASELINE_LEGACY_DECOMMISSION,
        PERMISSION_CONFIG_MUTATE,
        PERMISSION_CONFIG_ROLLBACK,
    },
    "governance_officer": {
        PERMISSION_BASELINE_CANDIDATE_CREATE,
        PERMISSION_BASELINE_PROMOTE,
        PERMISSION_BASELINE_DEACTIVATE,
        PERMISSION_BASELINE_LEGACY_DECOMMISSION,
        PERMISSION_CONFIG_MUTATE,
        PERMISSION_CONFIG_ROLLBACK,
    },
    "lead_engineer": {
        PERMISSION_BASELINE_CANDIDATE_CREATE,
        PERMISSION_BASELINE_PROMOTE,
        PERMISSION_CONFIG_MUTATE,
        PERMISSION_CONFIG_ROLLBACK,
    },
    "promoter": {
        PERMISSION_BASELINE_PROMOTE,
    },
    "deactivator": {
        PERMISSION_BASELINE_DEACTIVATE,
    },
    "decommissioner": {
        PERMISSION_BASELINE_LEGACY_DECOMMISSION,
    },
    "author": {
        PERMISSION_BASELINE_CANDIDATE_CREATE,
        PERMISSION_CONFIG_MUTATE,
    },
    "viewer": set(),
    "guest": set(),
}


def get_current_user(request: Request) -> dict[str, Any]:
    """
    ADR-060: Authoritative authenticated principal context resolution.
    Identity and authorization claims are extracted exclusively from request context
    (request.state.user) as set and verified by upstream authentication middleware.
    Client-controlled HTTP headers (e.g. X-Actor, X-Operator-Principal) and request body
    parameters are strictly rejected and never used as fallback identity or authorization.
    Requests without a verified authenticated principal fail closed with HTTP 401 Unauthorized.
    """
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required: baseline governance operations require a verified authenticated operator principal."
        )
    if isinstance(user, dict):
        return user
    if isinstance(user, str) and user.strip():
        # String user provides identity, but lacks role/permission claims (fails closed on authorization)
        return {"username": user.strip()}

    raise HTTPException(
        status_code=403,
        detail="Forbidden: malformed authorization claims structure in request context."
    )


def get_current_actor(request: Request) -> str:
    """
    ADR-060: Strict authenticated operator principal resolution.
    Extracts authenticated principal identifier from request context (request.state.user).
    """
    user = getattr(request.state, "user", None)
    if user:
        if isinstance(user, dict):
            principal = user.get("username") or user.get("id") or user.get("sub")
            if principal and str(principal).strip():
                return str(principal).strip()
        elif isinstance(user, str) and user.strip():
            return user.strip()

    raise HTTPException(
        status_code=401,
        detail="Authentication required: baseline governance operations require a verified authenticated operator principal."
    )


def require_permissions(*required_permissions: str):
    """
    Phase H2.5-D.3 Stage C: Multi-permission positive authorization dependency factory.
    Enforces fail-closed authorization contract requiring ALL specified permissions:
    - Missing authenticated principal -> HTTP 401
    - Explicit revocation (is_operator is False) -> HTTP 403
    - Conflicting, ambiguous, or malformed role/roles claims -> HTTP 403
    - Unknown role -> HTTP 403
    - Restricted roles (viewer, guest) attempting mutation -> HTTP 403 (Hard deny)
    - Bare permissions without governance role -> HTTP 403
    - Unrecognized permission strings outside canonical vocabulary -> HTTP 403
    - Explicit permissions exceeding role envelope -> HTTP 403
    - Lacks any required permission -> HTTP 403
    - Client headers -> Strictly ignored
    """
    def dependency(
        user: dict[str, Any] = Depends(get_current_user),
    ) -> str:
        actor = user.get("username") or user.get("id") or user.get("sub")
        if not actor or not str(actor).strip():
            actor = "authenticated_operator"
        else:
            actor = str(actor).strip()

        # 1. Explicit revocation check (takes precedence over all claims)
        if user.get("is_operator") is False:
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: actor '{actor}' is explicitly not authorized as an operator."
            )

        # 2. Extract and normalize role claims from 'role' and 'roles'
        raw_role = user.get("role")
        raw_roles = user.get("roles")

        role_set: set[str] | None = None
        roles_set: set[str] | None = None

        if raw_role is not None:
            if isinstance(raw_role, str):
                cleaned = raw_role.strip().lower()
                if not cleaned:
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: malformed role structure."
                    )
                role_set = {cleaned}
            elif isinstance(raw_role, (list, set, tuple)):
                if not all(isinstance(r, str) and r.strip() for r in raw_role):
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: malformed role structure."
                    )
                role_set = {r.strip().lower() for r in raw_role}
            else:
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: malformed role structure."
                )

        if raw_roles is not None:
            if isinstance(raw_roles, str):
                cleaned = raw_roles.strip().lower()
                if not cleaned:
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: malformed role structure."
                    )
                roles_set = {cleaned}
            elif isinstance(raw_roles, (list, set, tuple)):
                if not all(isinstance(r, str) and r.strip() for r in raw_roles):
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: malformed role structure."
                    )
                roles_set = {r.strip().lower() for r in raw_roles}
            else:
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: malformed role structure."
                )

        # Collision detection: if both 'role' and 'roles' are present, they must represent the identical set
        if role_set is not None and roles_set is not None:
            if role_set != roles_set:
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: conflicting 'role' and 'roles' claims in request context."
                )
            effective_roles = role_set
        elif role_set is not None:
            effective_roles = role_set
        elif roles_set is not None:
            effective_roles = roles_set
        else:
            effective_roles = None

        # 3. Evaluate explicit permissions claim
        raw_perms = user.get("permissions")
        explicit_perms: set[str] | None = None

        if raw_perms is not None:
            if not isinstance(raw_perms, (list, set, tuple)):
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: malformed authorization claims in request context."
                )
            explicit_perms = set()
            for p in raw_perms:
                if not isinstance(p, str) or not p.strip():
                    raise HTTPException(
                        status_code=403,
                        detail="Forbidden: malformed authorization permission claim."
                    )
                perm_clean = p.strip()
                if perm_clean not in VALID_BASELINE_PERMISSIONS:
                    raise HTTPException(
                        status_code=403,
                        detail=f"Forbidden: unrecognized baseline permission '{perm_clean}'."
                    )
                explicit_perms.add(perm_clean)

        # 4. Fail-closed check: No role and no permissions
        if effective_roles is None and explicit_perms is None:
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: actor '{actor}' has no assigned roles or permissions."
            )

        # 5. Bare permission check: Explicit permissions without a valid governance role fail closed
        if effective_roles is None and explicit_perms is not None:
            raise HTTPException(
                status_code=403,
                detail="Forbidden: explicit permission claims require a valid governance role."
            )

        # At this point, effective_roles is guaranteed to be a non-empty set of strings.
        # 6. Validate all roles against canonical catalog
        for r in effective_roles:
            if r not in ROLE_PERMISSIONS_CATALOG:
                raise HTTPException(
                    status_code=403,
                    detail=f"Forbidden: unknown role '{r}'."
                )

        # 7. Restricted-role hard deny check: viewer and guest can NEVER execute baseline mutations
        restricted_present = effective_roles.intersection(RESTRICTED_ROLES)
        if restricted_present:
            restricted_str = ", ".join(sorted(restricted_present))
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: restricted role(s) '{restricted_str}' cannot exercise baseline mutation permissions."
            )

        # 8. Compute allowable role envelope
        role_envelope: set[str] = set()
        for r in effective_roles:
            role_envelope.update(ROLE_PERMISSIONS_CATALOG[r])

        # 9. Explicit permission envelope containment: explicit permissions CANNOT expand role envelope
        if explicit_perms is not None:
            unauthorized_expansions = explicit_perms - role_envelope
            if unauthorized_expansions:
                unauth_str = ", ".join(sorted(unauthorized_expansions))
                roles_str = ", ".join(sorted(effective_roles))
                raise HTTPException(
                    status_code=403,
                    detail=f"Forbidden: explicit permission(s) '{unauth_str}' exceed allowable envelope for role(s) '{roles_str}'."
                )

        # Effective user permissions are the role envelope
        user_permissions = role_envelope

        # 10. Positive permission gate: Check all required permissions
        for req_perm in required_permissions:
            if req_perm not in user_permissions:
                raise HTTPException(
                    status_code=403,
                    detail=f"Forbidden: actor '{actor}' lacks required permission '{req_perm}'."
                )

        return actor

    return dependency


def require_permission(required_permission: str):
    """Backwards compatibility alias forwarding single permission to require_permissions."""
    return require_permissions(required_permission)


get_candidate_operator = require_permission(PERMISSION_BASELINE_CANDIDATE_CREATE)
get_promote_operator = require_permission(PERMISSION_BASELINE_PROMOTE)
get_deactivate_operator = require_permission(PERMISSION_BASELINE_DEACTIVATE)
get_authorized_operator = get_promote_operator  # Backwards compatibility alias
get_decommission_operator = require_permission(PERMISSION_BASELINE_LEGACY_DECOMMISSION)
get_config_mutate_operator = require_permission(PERMISSION_CONFIG_MUTATE)
get_config_rollback_operator = require_permission(PERMISSION_CONFIG_ROLLBACK)
get_transition_operator = require_permissions(
    PERMISSION_BASELINE_LEGACY_DECOMMISSION,
    PERMISSION_BASELINE_PROMOTE,
)


def baseline_conflict_to_http(exc: BaselineConflictError) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={"message": str(exc), "error_code": exc.error_code, "detail": exc.detail},
    )


def require_token_operator(request: Request) -> dict[str, Any]:
    """Require a principal authenticated with the local Bearer token.

    Log content is the most sensitive read surface (redaction only catches known secret
    shapes), so the tokenless loopback viewer may list log sources but not read them.
    """
    user = getattr(request.state, "user", None)
    if not isinstance(user, dict) or user.get("is_operator") is not True:
        raise HTTPException(
            status_code=401,
            detail="Authentication required: reading log content requires the local operator Bearer token.",
        )
    return user
