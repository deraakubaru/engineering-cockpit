# Phase H2.5-D.1-A — Operator Authorization Fail-Closed Correction Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A  
**Mode:** BOUNDED IMPLEMENTATION + TARGETED SECURITY VERIFICATION  
**Architecture Authority:** ADR-059, ADR-060, Phase H1, Phase H2.1–H2.4-B.2, Phases H2.5-A through H2.5-D.1  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Date:** 2026-11-18  

---

## 1. Initial Security Audit

### 1.1 Git Status & Commit Baseline
- **HEAD Commit:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Branch:** `main` (clean sync with upstream)

### 1.2 Prior Authorization Flaws Identified
Prior to this correction, the authorization logic in `backend/app/api/v1/router.py` suffered from four critical security limitations:
1. **Denylist-based Filtering:** `get_authorized_operator` checked whether `role` was in `{"viewer", "guest", "readonly", "auditor"}`. Any unrecognized role (e.g. `role: "contractor"`), missing role, or unparsed string user defaulted to granting authorization.
2. **Coarse-Grained Permissions:** No operation-specific permissions existed; promotion and deactivation shared an ambiguous check, and candidate creation only checked authentication without requiring authorization.
3. **Implicit Privileges:** Promotion permission could implicitly permit deactivation, and vice-versa.
4. **Vulnerable Fallbacks:** A bare string username or ambiguous user claim bypassed role validation.

---

## 2. Required Authorization Contract Implementation

The denylist approach was completely eliminated and replaced by an **explicit positive authorization contract** in `backend/app/api/v1/router.py`.

### 2.1 Canonical Operation-Specific Permissions
```python
PERMISSION_BASELINE_CANDIDATE_CREATE = "baseline:candidate:create"
PERMISSION_BASELINE_PROMOTE = "baseline:promote"
PERMISSION_BASELINE_DEACTIVATE = "baseline:deactivate"
```

### 2.2 Canonical Role-to-Permission Catalog
```python
ROLE_PERMISSIONS_CATALOG: dict[str, set[str]] = {
    "operator": {
        PERMISSION_BASELINE_CANDIDATE_CREATE,
        PERMISSION_BASELINE_PROMOTE,
        PERMISSION_BASELINE_DEACTIVATE,
    },
    "governance_officer": {
        PERMISSION_BASELINE_CANDIDATE_CREATE,
        PERMISSION_BASELINE_PROMOTE,
        PERMISSION_BASELINE_DEACTIVATE,
    },
    "lead_engineer": {
        PERMISSION_BASELINE_CANDIDATE_CREATE,
        PERMISSION_BASELINE_PROMOTE,
    },
    "promoter": {
        PERMISSION_BASELINE_PROMOTE,
    },
    "deactivator": {
        PERMISSION_BASELINE_DEACTIVATE,
    },
    "author": {
        PERMISSION_BASELINE_CANDIDATE_CREATE,
    },
    "viewer": set(),
    "guest": set(),
}
```

### 2.3 Fail-Closed Authorization Logic
The `require_permission(required_permission: str)` dependency factory enforces:
1. **Authentication:** Missing principal context fails closed with `HTTP 401 Unauthorized`.
2. **Explicit Revocation:** `is_operator=False` immediately raises `HTTP 403 Forbidden`.
3. **Explicit Permissions Claim:** If `permissions` is present, it must be a list/set/tuple of strings; malformed claims raise `HTTP 403 Forbidden`.
4. **Role Validation:** If `role`/`roles` is present, it is validated against `ROLE_PERMISSIONS_CATALOG`. Unrecognized roles raise `HTTP 403 Forbidden`.
5. **No Assumed Rights:** If neither explicit permissions nor a recognized role is present, authorization fails closed with `HTTP 403 Forbidden`.
6. **Positive Enforcement:** The exact `required_permission` must be present in the resolved user permissions; otherwise, `HTTP 403 Forbidden` is raised.
7. **Client Header Immunity:** Client headers (`X-Actor`, `X-Operator-Principal`) are completely ignored.

---

## 3. Endpoint Enforcement Matrix

| Endpoint | HTTP Method | Enforced Dependency | Required Permission | Access Policy |
| :--- | :---: | :--- | :--- | :--- |
| `/harness/baseline/candidate` | `POST` | `Depends(get_candidate_operator)` | `baseline:candidate:create` | Mutative; positive authorization |
| `/harness/baseline/validate` | `POST` | *None* | *None* | Read-only audit; non-mutating |
| `/harness/baseline/promote` | `POST` | `Depends(get_promote_operator)` | `baseline:promote` | Mutative; positive authorization |
| `/harness/baseline/deactivate` | `POST` | `Depends(get_deactivate_operator)` | `baseline:deactivate` | Mutative; positive authorization |
| `/harness/baseline/active` | `GET` | *None* | *None* | Read-only query; non-mutating |
| `/harness/baseline/history` | `GET` | *None* | *None* | Read-only query; non-mutating |

---

## 4. Security Verification: The 11 Targeted Tests

All 11 targeted security tests required by the specification were implemented in `backend/tests/test_phase_h2_5_baseline_lifecycle.py` and executed against actual endpoints via FastAPI `TestClient`:

| # | Test Function | Test Vector | Expected Outcome | Actual Result | Status |
| :---: | :--- | :--- | :--- | :--- | :---: |
| **1** | `test_auth_1_unauthenticated_request_rejected` | No authenticated principal | HTTP 401 on `/candidate`, `/promote`, `/deactivate` | 401 Unauthorized | **PASS** |
| **2** | `test_auth_2_explicit_authorized_operator_allowed` | `role: "operator"` | HTTP 200 on `/candidate`, `/promote`, `/deactivate` | 200 OK | **PASS** |
| **3** | `test_auth_3_viewer_role_rejected_with_403` | `role: "viewer"` | HTTP 403 on `/candidate`, `/promote`, `/deactivate` | 403 Forbidden | **PASS** |
| **4** | `test_auth_4_unknown_role_rejected_with_403` | `role: "unrecognized_contractor"` | HTTP 403 on candidate creation | 403 Forbidden ("unknown role") | **PASS** |
| **5** | `test_auth_5_missing_role_and_permission_rejected_with_403` | User with identity only (`{"username": "bare"}`) | HTTP 403 on promote | 403 Forbidden ("no assigned roles") | **PASS** |
| **6** | `test_auth_6_malformed_authorization_claims_rejected_with_403` | `permissions: 99999` or `role: 12345` | HTTP 403 across endpoints | 403 Forbidden ("malformed claims") | **PASS** |
| **7** | `test_auth_7_spoofed_headers_never_grant_authorization` | `X-Operator-Principal: admin`, `X-Role: operator` | HTTP 401 (headers ignored) | 401 Unauthorized | **PASS** |
| **8** | `test_auth_8_candidate_creation_without_permission_rejected_with_403` | User with `["baseline:promote"]` calling `/candidate` | HTTP 403 on candidate creation | 403 Forbidden (missing perm) | **PASS** |
| **9** | `test_auth_9_promotion_permission_does_not_grant_deactivation` | User with `["baseline:promote"]` calling `/deactivate` | HTTP 403 on deactivation | 403 Forbidden (missing perm) | **PASS** |
| **10** | `test_auth_10_deactivation_permission_does_not_grant_promotion` | User with `["baseline:deactivate"]` calling `/promote` | HTTP 403 on promotion | 403 Forbidden (missing perm) | **PASS** |
| **11** | `test_auth_11_readonly_validation_does_not_mutate_sqlite_state` | POST `/validate` with candidate | DB state & row counts 100% unchanged | Exact count match (0 mutations) | **PASS** |

---

## 5. Non-Regression Verification Record

The full Domain G regression suite was executed across all six modules:

```
=================================== Domain G Test Execution ===================================
backend/tests/test_phase_h1_harness_mapping.py            9 PASSED
backend/tests/test_phase_h2_http_extraction.py            7 PASSED
backend/tests/test_phase_h2_db_extraction.py             23 PASSED
backend/tests/test_phase_h2_env_extraction.py            15 PASSED
backend/tests/test_phase_h2_unified_classifier.py        12 PASSED
backend/tests/test_phase_h2_5_baseline_lifecycle.py      42 PASSED
------------------------------------------------------------------------------------------------
Total Passing Tests:                                    108 PASSED (100% SUCCESS)
Execution Duration:                                      31.54s
Failures / Regressions:                                  0
================================================================================================
```

---

## 6. Strict Scope Adherence Audit

1. **Exact Files Changed:**
   - `backend/app/api/v1/router.py`: Replaced denylist with explicit positive authorization; operation-specific permission dependencies.
   - `backend/tests/test_phase_h2_5_baseline_lifecycle.py`: Added the 11 targeted authorization tests and updated lifecycle test fixtures.
   - `document/PHASE_H2_5_D1_A_OPERATOR_AUTHORIZATION_REPORT.md`: This report.
2. **Zero Schema Migrations:** No migrations executed; existing database schema unchanged.
3. **Zero Extractor/Classifier Modifications:** H1–H2.4 extraction and classification code left completely untouched.
4. **Zero Live Database Mutations:** Live database `.cockpit_data/cockpit.sqlite3` retains exactly Revisions 1 and 2; zero baseline candidates created or promoted on production.
5. **Zero Managed Repository Mutations:** Workspace directories in `C:\laragon\www\*` experienced zero changes.
6. **Zero New External Dependencies:** Standard FastAPI and Starlette dependencies utilized.

---

## 7. Completion Gate

Phase **H2.5-D.1-A** is **COMPLETE & LOCKED**. Operator authorization is positively established from trusted context, denylist logic is eliminated, and each mutative baseline operation enforces its own granular permission claim.
