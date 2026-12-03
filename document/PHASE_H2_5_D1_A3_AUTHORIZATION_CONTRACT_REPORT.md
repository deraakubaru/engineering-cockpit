# Phase H2.5-D.1-A.3 — Authorization Contract & Precedence Hardening Report
## Gate D.1-A.3: Hardened Role Envelopes, Restricted Role Deny, Collision Rejection & Canonical Vocabulary Enforcement

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.3  
**Architecture Authority:** ADR-021, ADR-040, ADR-049, ADR-059, ADR-060, Phase H1–H2.4-B.2, Phases H2.5-A through H2.5-D.1-A.2  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Mode:** BOUNDED IMPLEMENTATION & TARGETED SECURITY VERIFICATION  
**Date:** 2026-11-18  

---

## 1. Executive Summary & Scope Attestation

Phase H2.5-D.1-A.3 was executed as a **bounded implementation and targeted verification turn** to remediate the authorization evaluation weaknesses identified in H2.5-D.1-A.2 without reopening baseline lifecycle orchestration or mutating persistent state.

### Strict Scope & Non-Mutation Attestation
- **Git HEAD Baseline:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Allowed Production Files Modified:** Exactly **1 file** (`backend/app/api/v1/router.py`).
- **Allowed Test Files Modified:** Exactly **1 file** (`backend/tests/test_phase_h2_5_baseline_lifecycle.py`).
- **Forbidden Components Untouched:**
  - `baseline_service.py`: Untouched.
  - `canonical_hasher.py`: Untouched.
  - Extractors (HTTP, DB, ENV) & Classifiers (H1–H2.4): Untouched.
  - Database schema & SQLite persistent state: **0 migrations, 0 record mutations**.
  - Managed repositories in `C:\laragon\www\*`: **0 file mutations**.
- **Execution Gate Status:** D.2 (Multi-process Concurrency) and D.3 (Candidate Capture) remain **HELD**.

---

## 2. Code Modifications & Architectural Rationale

### 2.1 File: `backend/app/api/v1/router.py`

#### A. Canonical Vocabulary & Restricted Roles Definitions
```python
# Canonical operation-specific baseline permissions (H2.5-D.1-A & H2.5-D.1-A.3)
PERMISSION_BASELINE_CANDIDATE_CREATE = "baseline:candidate:create"
PERMISSION_BASELINE_PROMOTE = "baseline:promote"
PERMISSION_BASELINE_DEACTIVATE = "baseline:deactivate"

# Canonical vocabulary of valid baseline permissions (Phase H2.5-D.1-A.3)
VALID_BASELINE_PERMISSIONS: set[str] = {
    PERMISSION_BASELINE_CANDIDATE_CREATE,
    PERMISSION_BASELINE_PROMOTE,
    PERMISSION_BASELINE_DEACTIVATE,
}

# Restricted roles that are strictly prohibited from exercising baseline mutation permissions
RESTRICTED_ROLES: set[str] = {"viewer", "guest"}
```
**Rationale:** Explicitly bounds permission strings to the ratified vocabulary. Any permission outside this set fails closed. Delineates `viewer` and `guest` as explicitly restricted roles.

#### B. Deterministic Normalization & Collision Detection for `role` vs. `roles`
```python
# 2. Extract and normalize role claims from 'role' and 'roles'
raw_role = user.get("role")
raw_roles = user.get("roles")

role_set: set[str] | None = None
roles_set: set[str] | None = None

if raw_role is not None:
    ...
    role_set = {cleaned}
if raw_roles is not None:
    ...
    roles_set = {r.strip().lower() for r in raw_roles}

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
```
**Rationale (SEC-H25-04):** Excises truthiness-based shadowing (`raw_role = role or roles`). Both claims are parsed into normalized sets. If both exist and differ, the system fails closed immediately with `HTTP 403 Forbidden`.

#### C. Bare Permission Claim Rejection (Provenance Guard)
```python
# 5. Bare permission check: Explicit permissions without a valid governance role fail closed
if effective_roles is None and explicit_perms is not None:
    raise HTTPException(
        status_code=403,
        detail="Forbidden: explicit permission claims require a valid governance role."
    )
```
**Rationale:** Prevents unanchored permission strings from granting rights. Explicit permission grants must be anchored to an authorized governance role.

#### D. Restricted-Role Hard Deny (SEC-H25-03)
```python
# 7. Restricted-role hard deny check: viewer and guest can NEVER execute baseline mutations
restricted_present = effective_roles.intersection(RESTRICTED_ROLES)
if restricted_present:
    restricted_str = ", ".join(sorted(restricted_present))
    raise HTTPException(
        status_code=403,
        detail=f"Forbidden: restricted role(s) '{restricted_str}' cannot exercise baseline mutation permissions."
    )
```
**Rationale:** Replaces the naive additive union model. If an authenticated principal carries `viewer` or `guest`, all baseline mutation endpoints fail closed with `HTTP 403 Forbidden`, regardless of any explicit permission claims attached to the user.

#### E. Role Envelope Containment (No Escalation Outside Envelope)
```python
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

# Effective user permissions are bounded strictly by the role envelope
user_permissions = role_envelope
```
**Rationale:** Ensures specialized roles (such as `promoter`) cannot have their privileges expanded beyond their role envelope by unauthorized permission grants (e.g. attempting to give `baseline:deactivate` to a `promoter`).

---

## 3. Targeted Test Suite Expansion & Results

In `backend/tests/test_phase_h2_5_baseline_lifecycle.py`, tests 8, 9, and 10 were anchored with explicit roles (`promoter`, `deactivator`), and **six new targeted security tests** (`test_auth_12` through `test_auth_17`) were implemented.

### 3.1 Verification Results for the Six New Security Tests

| Test Identifier | Tested Claim & Action | Expected Result | Actual Outcome | Status |
| :--- | :--- | :--- | :--- | :---: |
| `test_auth_12_auditor_viewer_with_explicit_promote_rejected_with_403` | Auditor with `role: "viewer"`, `permissions: ["baseline:promote"]` calling `POST /promote` | HTTP 403 Forbidden (`restricted role(s) 'viewer' cannot exercise baseline mutation permissions`) | HTTP 403 Forbidden | **PASSED** |
| `test_auth_13_guest_with_explicit_deactivate_rejected_with_403` | Visitor with `role: "guest"`, `permissions: ["baseline:deactivate"]` calling `POST /deactivate` | HTTP 403 Forbidden (`restricted role(s) 'guest' cannot exercise baseline mutation permissions`) | HTTP 403 Forbidden | **PASSED** |
| `test_auth_14_promoter_with_explicit_deactivate_envelope_exceeded_rejected_with_403` | Promoter with `role: "promoter"`, `permissions: ["baseline:deactivate"]` calling `POST /deactivate` | HTTP 403 Forbidden (`exceed allowable envelope for role(s) 'promoter'`) | HTTP 403 Forbidden | **PASSED** |
| `test_auth_15_conflicting_role_and_roles_claims_rejected_with_403` | User with conflicting `role: "viewer"` vs. `roles: ["operator"]` calling `POST /candidate` | HTTP 403 Forbidden (`conflicting 'role' and 'roles' claims in request context`); matching claims pass (200) | HTTP 403 / HTTP 200 | **PASSED** |
| `test_auth_16_bare_permission_without_role_rejected_with_403` | User with `permissions: ["baseline:promote"]` and `role: None` calling `POST /promote` | HTTP 403 Forbidden (`explicit permission claims require a valid governance role`) | HTTP 403 Forbidden | **PASSED** |
| `test_auth_17_unrecognized_permission_string_rejected_with_403` | User with `role: "operator"`, `permissions: ["baseline:super_admin_override"]` calling `POST /candidate` | HTTP 403 Forbidden (`unrecognized baseline permission 'baseline:super_admin_override'`) | HTTP 403 Forbidden | **PASSED** |

---

## 4. Empirical Test Inventory Reconciliation

All tests were executed directly using `pytest` under `Python 3.14.6`.

### 4.1 Module-by-Module Test Inventory

```
=================================== Domain G Test Execution ===================================
backend/tests/test_phase_h1_harness_mapping.py            9 PASSED
backend/tests/test_phase_h2_http_extraction.py            7 PASSED
backend/tests/test_phase_h2_db_extraction.py             23 PASSED
backend/tests/test_phase_h2_env_extraction.py            15 PASSED
backend/tests/test_phase_h2_unified_classifier.py        12 PASSED
backend/tests/test_phase_h2_5_baseline_lifecycle.py      48 PASSED (42 pre-existing + 6 new)
------------------------------------------------------------------------------------------------
Total Executed Tests:                                   114 PASSED (100% GREEN)
Execution Duration:                                      49.71s
Failures / Errors / Regressions:                          0
================================================================================================
```

### 4.2 Exact Mathematical Reconciliation
$$\text{Previous Total (H2.5-D.1-A.1)} = \mathbf{108} \text{ tests}$$
$$\text{New Tests Added in H2.5-D.1-A.3} = +\mathbf{6} \text{ targeted tests (test\_auth\_12 through 17)}$$
$$\text{Updated Total} = 108 + 6 = \mathbf{114} \text{ tests}$$

---

## 5. Live Database & Workspace Non-Mutation Proof

### 5.1 Live SQLite Database State (`.cockpit_data/cockpit.sqlite3`)
Pristine state verified via direct SQLite query against `resource_configs`:
- Total `resource_configs` records: **12**.
- Anchor Gateway (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`) records:
  - Revision 1: `is_active = 0` (superseded)
  - Revision 2: `is_active = 1` (active)
- **Candidate Revision 3 records in production DB:** **0**.
- **Schema DDL migrations executed:** **0**.

### 5.2 Managed Repositories (`C:\laragon\www\*`)
- `backend-wms-daily`, `web-daily`, `backend-pos-daily`: **0 file modifications**.

---

## 6. Security Boundary Status & Remaining Work

In accordance with gate instructions, **Phase H2.5-D.1-A.3 closes exclusively the authorization evaluation logic weakness**. The remaining security findings from H2.5-D.1-A.2 remain scheduled in the phased roadmap:

| Phase | Focus Area | Status |
| :--- | :--- | :---: |
| **H2.5-D.1-A.3** | **Authorization Contract & Precedence Hardening** | **CLOSED (Verified)** |
| **H2.5-D.1-A.4** | **LOCAL Security Boundary Hardening (CORS allowlist & read-only threat model)** | **QUEUED (Next)** |
| **H2.5-D.1-A.5** | **Authentication Adapter Architecture (Trusted ASGI middleware & principal path)** | **QUEUED** |
| **H2.5-D.1-A.6** | **Governance Policy Ratification (Domain G Specification decoupling from ADR-060)** | **QUEUED** |
| **H2.5-D.1 Closure** | **Final Security Matrix & Verification Closure** | **QUEUED** |
| **H2.5-D.2** | **Multi-Process Concurrency Stress Testing** | **HELD** |
| **H2.5-D.3** | **First Modern Baseline Candidate Capture** | **HELD** |
