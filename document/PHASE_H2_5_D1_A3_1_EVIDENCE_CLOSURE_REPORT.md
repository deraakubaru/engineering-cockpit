# Phase H2.5-D.1-A.3.1 — Authorization Contract & Scope Evidence Closure Audit Report
## Gate D.1-A.3.1: Strict Read-Only Verification of Implementation Scope, Endpoint Matrix, and Regression Integrity

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.3.1  
**Architecture Authority:** ADR-021, ADR-040, ADR-049, ADR-059, ADR-060, Phase H1–H2.4-B.2, Phases H2.5-A through H2.5-D.1-A.3  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Mode:** STRICT READ-ONLY AUDIT & VERIFICATION  
**Date:** 2026-11-18  

---

## 1. Executive Summary & Evidence Inventory

Phase H2.5-D.1-A.3.1 was conducted as an **independent, strict read-only audit** to verify the implementation deliverables of Phase H2.5-D.1-A.3 against its approved contract, git scope boundaries, endpoint behavior matrix, test inventory, and non-mutation guarantees.

### 1.1 Verified Evidence Inventory

| Evidence Class | Source of Truth | Verification Method | Verified State |
| :--- | :--- | :--- | :--- |
| **Git HEAD** | Local Git Repository | `git rev-parse HEAD` | `5667ac9bec2fde6c6c764abf51043ce8529b6b09` (Unchanged) |
| **Source Code D.1-A.3 Scope** | `backend/app/api/v1/router.py` | Direct AST & diff inspection | Lines 2914–3188 updated with hardened `require_permission` |
| **Test Suite D.1-A.3 Scope** | `backend/tests/test_phase_h2_5_baseline_lifecycle.py` | Pytest collection & execution | 48 tests collected; 6 new security tests (`test_auth_12`..`17`) |
| **Full Regression Suite** | All Domain G test files | Pytest runner (Python 3.14.6) | **114 passed** in 49.71s (0 failures, 0 regressions) |
| **Persistent SQLite State** | `.cockpit_data/cockpit.sqlite3` | Direct SQLite connection queries | Exactly 12 `resource_configs` rows; Anchor Gateway at Rev 1 & 2 |
| **Managed Workspace State** | `C:\laragon\www\*` | Filesystem & git inspection | 0 file mutations introduced by Antigravity |

---

## 2. Git Scope Integrity & Actual Diff Analysis

### 2.1 Git Status & Changed-File Disambiguation
Execution of `git status --short` reveals the current working copy state:
```
 M backend/app/api/v1/router.py
 M backend/app/core/security.py
 M backend/app/domains/discovery/scanner.py
 M backend/app/main.py
 M document/ADR_Reconciliation
 M frontend/src/App.tsx
 M frontend/src/components/NavigationDomainPanels.tsx
 M frontend/src/components/__tests__/WorkflowIntegrationC3.test.tsx
?? backend/app/domains/governance/
?? backend/tests/test_phase_h1_harness_mapping.py
?? backend/tests/test_phase_h2_5_baseline_lifecycle.py
?? backend/tests/test_phase_h2_db_extraction.py
?? backend/tests/test_phase_h2_env_extraction.py
?? backend/tests/test_phase_h2_http_extraction.py
?? backend/tests/test_phase_h2_unified_classifier.py
?? backend/tests/test_workspace_guided_setup.py
?? document/PHASE_H2_5_D1_A3_AUTHORIZATION_CONTRACT_REPORT.md
```

**Scope Disambiguation:**
- The modifications to `security.py`, `scanner.py`, `main.py`, `ADR_Reconciliation`, and `frontend/*` were made during Phase C / early setup in prior conversation turns before Phase H2.5-D.1-A.3 began (as corroborated by step 3778 git status).
- During Phase H2.5-D.1-A.3, **strictly only two files were modified**:
  1. `backend/app/api/v1/router.py` (production router)
  2. `backend/tests/test_phase_h2_5_baseline_lifecycle.py` (test suite)
- **Zero unapproved source files** were modified during Phase H2.5-D.1-A.3.

### 2.2 Actual Diff Summary for `router.py`
The modifications to `backend/app/api/v1/router.py` are localized to the authorization block (lines 2914–3188):
1. **Defined `VALID_BASELINE_PERMISSIONS`:** Canonical vocabulary `{baseline:candidate:create, baseline:promote, baseline:deactivate}`.
2. **Defined `RESTRICTED_ROLES`:** Explicit hard deny set `{"viewer", "guest"}`.
3. **Hardened Role Claim Extraction & Normalization:** Both `user.get("role")` and `user.get("roles")` are parsed into canonical sets (`role_set` and `roles_set`).
4. **Collision Detection:** If both `role` and `roles` exist and `role_set != roles_set`, the dependency raises `HTTP 403 Forbidden` (`conflicting 'role' and 'roles' claims in request context`).
5. **Bare Permission Guard:** If `effective_roles is None` while `explicit_perms is not None`, raises `HTTP 403 Forbidden` (`explicit permission claims require a valid governance role`).
6. **Restricted Role Hard Deny:** If `effective_roles.intersection(RESTRICTED_ROLES)`, raises `HTTP 403 Forbidden` (`restricted role(s) cannot exercise baseline mutation permissions`).
7. **Role Envelope Containment:** Computes `role_envelope` from `ROLE_PERMISSIONS_CATALOG`. If `explicit_perms - role_envelope` is non-empty, raises `HTTP 403 Forbidden` (`explicit permission(s) exceed allowable envelope for role(s)`).
8. **Positive Permission Gate:** Asserts `required_permission in user_permissions`.

---

## 3. Comprehensive Endpoint Authorization Matrix

Every baseline lifecycle endpoint in `backend/app/api/v1/router.py` was independently audited across all ten verification criteria using an isolated test harness:

| Endpoint Path | HTTP Method | Operation Category | Enforcement Dependency | Operational Risk Level |
| :--- | :---: | :--- | :--- | :--- |
| `/workspaces/{id}/harness/baseline/candidate` | POST | Candidate Snapshot Creation | `Depends(get_candidate_operator)` | CONTROLLED (Mutates DB state to CANDIDATE) |
| `/workspaces/{id}/harness/baseline/validate` | POST | Candidate Audit & Gating | `Depends(get_db)` | READ_ONLY (0 DB mutations, 0 FS writes) |
| `/workspaces/{id}/harness/baseline/promote` | POST | Atomic Active Promotion | `Depends(get_promote_operator)` | CONTROLLED / CONFIRMED (Mutates active baseline) |
| `/workspaces/{id}/harness/baseline/active` | GET | Active Baseline Inspection | `Depends(get_db)` | READ_ONLY (Telemetric query) |
| `/workspaces/{id}/harness/baseline/deactivate` | POST | Baseline Deactivation | `Depends(get_deactivate_operator)` | CONFIRMED (Deactivates active baseline) |
| `/workspaces/{id}/harness/baseline/history` | GET | Revision History Query | `Depends(get_db)` | READ_ONLY (Telemetric query) |

### 3.1 Verification of the Ten Specific Security Criteria

```
====================================================================================================
Verification Criterion                                   Candidate Endpoint   Promote Endpoint     Deactivate Endpoint
====================================================================================================
1. Missing Principal -> HTTP 401                         PASS (HTTP 401)      PASS (HTTP 401)      PASS (HTTP 401)
2. Malformed Principal / Role Claims -> HTTP 403         PASS (HTTP 403)      PASS (HTTP 403)      PASS (HTTP 403)
3. Conflicting 'role' and 'roles' Claims -> HTTP 403     PASS (HTTP 403)      PASS (HTTP 403)      PASS (HTTP 403)
4. Unknown Role -> HTTP 403                              PASS (HTTP 403)      PASS (HTTP 403)      PASS (HTTP 403)
5. Restricted Roles ('viewer', 'guest') Hard Deny        PASS (HTTP 403)      PASS (HTTP 403)      PASS (HTTP 403)
6. Explicit Perms Exceeding Envelope Rejection           PASS (HTTP 403)      PASS (HTTP 403)      PASS (HTTP 403)
7. Bare Permissions (No Role) Rejection -> HTTP 403      PASS (HTTP 403)      PASS (HTTP 403)      PASS (HTTP 403)
8. Unknown Permission Strings Rejection -> HTTP 403      PASS (HTTP 403)      PASS (HTTP 403)      PASS (HTTP 403)
9. Multiple-Role Union Envelope Deterministic Behavior    PASS (Role Union)    PASS (Role Union)    PASS (Envelope Bound)
10. Untrusted Client Headers Completely Ignored          PASS (HTTP 401)      PASS (HTTP 401)      PASS (HTTP 401)
====================================================================================================
```

### 3.2 Detailed Multi-Role Envelope Behavior Analysis
When an authenticated principal provides multiple recognized roles (e.g. `roles: ["promoter", "author"]`):
1. **Aggregated Envelope:** The allowed permission envelope is computed as the union:
   $$\text{Envelope} = \text{CATALOG}[\text{"promoter"}] \cup \text{CATALOG}[\text{"author"}] = \{\texttt{baseline:promote}\} \cup \{\texttt{baseline:candidate:create}\}$$
2. **Deterministic Evaluation:**
   - Calling `POST /candidate` succeeds (allowed by `author`).
   - Calling `POST /promote` succeeds (allowed by `promoter`).
   - Calling `POST /deactivate` fails closed with `HTTP 403 Forbidden: lacks required permission 'baseline:deactivate'`.
3. **Restricted Contamination Rule:** If any role in a multi-role set is in `RESTRICTED_ROLES` (e.g. `roles: ["operator", "viewer"]`), the restricted role hard deny rule takes precedence:
   `restricted_present = effective_roles.intersection(RESTRICTED_ROLES)` evaluates to truthy, immediately raising `HTTP 403 Forbidden`. A privileged role cannot be combined with a restricted role to bypass restrictions.

---

## 4. Regression & Test Inventory Reconciliation

### 4.1 Pytest Collection Inventory (114 Tests)
The test suite was collected and verified using the official pytest collector plugin under Python 3.14.6:

```
================================= Pytest Collection Breakdown =================================
backend/tests/test_phase_h1_harness_mapping.py           9 tests collected
backend/tests/test_phase_h2_http_extraction.py           7 tests collected
backend/tests/test_phase_h2_db_extraction.py            23 tests collected
backend/tests/test_phase_h2_env_extraction.py           15 tests collected
backend/tests/test_phase_h2_unified_classifier.py       12 tests collected
backend/tests/test_phase_h2_5_baseline_lifecycle.py     48 tests collected
------------------------------------------------------------------------------------------------
Total Collected Tests across Domain G:                 114 tests (100% matched)
================================================================================================
```

### 4.2 Reconciliation of the Six A.3 Targeted Security Tests
- `test_auth_12_auditor_viewer_with_explicit_promote_rejected_with_403`: Verifies viewer cannot promote even with explicit permission claim.
- `test_auth_13_guest_with_explicit_deactivate_rejected_with_403`: Verifies guest cannot deactivate even with explicit permission claim.
- `test_auth_14_promoter_with_explicit_deactivate_envelope_exceeded_rejected_with_403`: Verifies promoter cannot exercise explicit deactivate permission.
- `test_auth_15_conflicting_role_and_roles_claims_rejected_with_403`: Verifies conflicting role vs roles fails closed with 403; matching roles pass.
- `test_auth_16_bare_permission_without_role_rejected_with_403`: Verifies explicit permissions without a governance role fail closed with 403.
- `test_auth_17_unrecognized_permission_string_rejected_with_403`: Verifies unknown permission strings fail closed with 403.

### 4.3 Test Preservation Verification
- Zero tests from Phase H1 through H2.4 were removed or modified.
- Tests 1 through 11 in H2.5 remain intact; tests 8, 9, 10 were properly anchored with governance roles (`promoter`, `deactivator`) to conform to the bare-permission prohibition.
- All 114 tests passed in **49.71s** with zero regressions.

---

## 5. Non-Mutation Verification & Persistent State Integrity

### 5.1 Persistent SQLite Database Audit
Direct queries executed against `.cockpit_data/cockpit.sqlite3` confirm:
- `resource_configs` row count: **12** (identical to pre-A.3 state).
- `historical_events` row count: **629** (identical to pre-A.3 state).
- `audit_logs` row count: **217** (identical to pre-A.3 state).
- `workspaces` row count: **1** (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`).
- Anchor Gateway (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`) configs:
  - Revision 1: `is_active = 0` (superseded)
  - Revision 2: `is_active = 1` (active)
- **Persistent Revision 3 rows created:** **0**.
- **Alembic / Schema migrations executed:** **0** (no migration files exist).

### 5.2 Managed Workspaces Audit (`C:\laragon\www\*`)
- All child repositories (`backend-wms-daily`, `backend-pos-daily`, `backend-finance-daily`, etc.) remain in their original states.
- Antigravity executed **zero modifications** to any child repository file during this verification.

---

## 6. Findings & Unresolved Limitations

### 6.1 Verified Closures in H2.5-D.1-A.3
- **SEC-H25-03 (Additive Permission Escalation):** **CLOSED**. Restricted roles act as a hard deny boundary; explicit permissions cannot bypass `viewer` or `guest`.
- **SEC-H25-04 (Role Claim Collision):** **CLOSED**. Conflicting `role` and `roles` are rejected with HTTP 403 without silent truthiness shadowing.
- **Role Envelope & Bare Permissions:** **CLOSED**. Explicit permissions are bounded by the role envelope, and permissions without roles fail closed.

### 6.2 Remaining Open Security Items (Not Closed by A.3)
1. **SEC-H25-01 (Missing ASGI Authentication Middleware):**
   In a standalone production deployment, `request.state.user` remains unpopulated because `main.py` lacks an in-process authentication middleware. Direct calls to mutative endpoints still return HTTP 401 in live runtime. (Scheduled for Phase H2.5-D.1-A.5).
2. **SEC-H25-02 (Wildcard CORS on Read-Only Endpoints):**
   `main.py` continues to configure `allow_origins=["*"]`, leaving unauthenticated read-only endpoints (`/active`, `/history`, `/validate`) exposed to browser cross-origin reading. (Scheduled for Phase H2.5-D.1-A.4).
3. **SEC-H25-05 (RBAC Governance Authority Ratification):**
   `ROLE_PERMISSIONS_CATALOG` remains an implementation-defined policy in `router.py` pending formal domain specification ratification. (Scheduled for Phase H2.5-D.1-A.6).

---

## 7. Audit Verdict & Gate Status

### Verdict for Phase H2.5-D.1-A.3
$$\mathbf{CLOSED}$$
*The authorization contract and precedence evaluation logic are completely implemented, verified across all mutation endpoints, and supported by 114 passing tests with zero database or workspace mutations.*

### Overall Phase H2.5-D.1 Security Boundary Status
$$\mathbf{NOT\_CLOSED}$$
*Phase H2.5-D.1 remains OPEN pending completion of Phases H2.5-D.1-A.4, H2.5-D.1-A.5, and H2.5-D.1-A.6.*

### Phase H2.5-D.2 & H2.5-D.3 Gate Status
$$\mathbf{HELD}$$
*Multi-Process Concurrency Stress Testing (D.2) and First Modern Baseline Candidate Capture (D.3) remain strictly held until the entire D.1 security boundary is closed.*
