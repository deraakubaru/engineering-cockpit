# Phase H2.5-D.1-A.1 — Authorization Provenance & Regression Closure Report
## Gate D.1-A.1: Security Provenance, Precedence Rules, Access Policy & Test Inventory Closure

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.1  
**Architecture Authority:** ADR-040, ADR-059, ADR-060, Phase H1, Phase H2.1–H2.4-B.2, Phases H2.5-A through H2.5-D.1-A  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Mode:** STRICT READ-ONLY VERIFICATION & SECURITY PROVENANCE AUDIT  
**Date:** 2026-11-18  

---

## 1. Executive Summary

Phase H2.5-D.1-A.1 is a bounded, read-only verification addendum resolving the three remaining architectural inquiries raised during the H2.5-D.1-A review:
1. **Security Provenance & Trust Boundary:** Tracing the lifecycle of `request.state.user` from upstream network transport to the internal FastAPI request context, establishing the authority of `ROLE_PERMISSIONS_CATALOG`, and verifying client-side tamper resistance.
2. **Conflict Resolution & Precedence Architecture:** Formally documenting the 6-tier fail-closed precedence pipeline governing interactions between `permissions`, `roles`, and revocation flags.
3. **Read-Only Endpoint Access Policy & Information Disclosure Assessment:** Formalizing the access policy for `/validate`, `/active`, and `/history` across deployment profiles (`LOCAL` vs. `SERVER`/`CLOUD`).
4. **Test Inventory Arithmetic Reconciliation ($98 \to 108$):** Providing an exact mathematical and empirical name-by-name reconciliation proving that the shift from 32 to 42 tests in H2.5 represents the replacement of one ad-hoc denylist test with 11 granular positive authorization tests ($32 - 1 + 11 = 42$).

In accordance with gate instructions, **zero modifications were made to application code, database schema, or live persistent state**.

---

## 2. Authentication Middleware Trace & Trust Boundary Anatomy

### 2.1 Runtime Topology & The `request.state.user` Lifecycle
An audit of `backend/app/main.py` and `backend/app/core/config.py` reveals the following architectural reality:
- **Deployment Profile:** Engineering Cockpit defaults to `DeploymentProfile.LOCAL` (ADR-040), binding exclusively to `127.0.0.1:8765` for local developer workstation execution alongside Laragon and Docker.
- **Middleware Chain:** In `main.py`, the only globally mounted ASGI middleware is `CORSMiddleware`. Engineering Cockpit does not run an internal OAuth2/OIDC token-issuing server; it is architected as an engineering command engine designed to sit behind or alongside authenticated developer tooling.
- **Upstream Claims Injection:** In enterprise, multi-user, or networked deployment modes (`SERVER`, `SELF_HOSTED`, `CLOUD`), incoming requests pass through an upstream reverse proxy (e.g. Traefik, Nginx, Envoy, or an ASGI authentication forwarder). The reverse proxy or authentication gateway validates the session/JWT and injects authenticated principal claims into ASGI `scope["state"]["user"]`.
- **FastAPI Request Extraction:** Within `backend/app/api/v1/router.py`, the dependency `get_current_user` extracts `request.state.user`:
  ```python
  user = getattr(request.state, "user", None)
  ```

### 2.2 Client-Side Tamper Resistance & The Trust Boundary
The trust boundary is strictly enforced at the Python process boundary:
1. **Zero Client Header Trust:** HTTP request headers (including `X-Actor`, `X-Operator-Principal`, `X-Role`, and `X-Permissions`) are completely ignored by `get_current_user`, `get_current_actor`, and `require_permission`.
2. **Zero Request Body Fallback:** Authorization claims cannot be passed in JSON payloads.
3. **Fail-Closed Standalone Behavior:** When Cockpit runs standalone on localhost without an upstream authentication forwarder setting `request.state.user`, any direct HTTP call to mutative baseline endpoints (`/candidate`, `/promote`, `/deactivate`) encounters `request.state.user is None` and **fails closed with `HTTP 401 Unauthorized`**.
4. **Tamper Impossibility:** An ordinary user, external script, or network caller has zero attack surface to manipulate `request.state.user` via HTTP transport, because `request.state` is an internal Starlette in-memory dictionary populated exclusively by server-side ASGI callables.

### 2.3 Authority of `ROLE_PERMISSIONS_CATALOG`
`ROLE_PERMISSIONS_CATALOG` in `router.py` is the canonical Role-Based Access Control (RBAC) governance contract established specifically for **Domain G (Autonomous Engineering Harness Governance)** under ADR-060. 

It defines six discrete governance roles tailored to the baseline lifecycle:
- `operator`, `governance_officer`: Full baseline governance authority (`baseline:candidate:create`, `baseline:promote`, `baseline:deactivate`).
- `lead_engineer`: Author and promoter (`baseline:candidate:create`, `baseline:promote`).
- `promoter`: Dedicated release promoter (`baseline:promote`).
- `deactivator`: Dedicated lifecycle deactivator (`baseline:deactivate`).
- `author`: Candidate baseline author (`baseline:candidate:create`).
- `viewer`, `guest`: Explicit zero-privilege empty set (`set()`).

---

## 3. Conflict Resolution, Precedence & Fail-Closed Behavior

When an authenticated principal provides claims containing both `role`/`roles` and `permissions`, the system processes them through a strict **6-tier fail-closed precedence pipeline**:

```mermaid
flowchart TD
    Start["Authenticated Principal (request.state.user)"] --> Tier1{"Tier 1: is_operator == False?"}
    Tier1 -- Yes --> Deny403_Revoked["HTTP 403 Forbidden (Explicitly Revoked)"]
    Tier1 -- No --> Tier2{"Tier 2: Unknown Role present?"}
    Tier2 -- Yes --> Deny403_Unknown["HTTP 403 Forbidden (Unknown Role)"]
    Tier2 -- No --> Tier3{"Tier 3: Evaluate Role Claims"}
    Tier3 --> Tier4{"Tier 4: Evaluate Explicit Permissions"}
    Tier4 --> Tier5{"Tier 5: Empty Claims? (No Role & No Perms)"}
    Tier5 -- Yes --> Deny403_Empty["HTTP 403 Forbidden (No Assigned Rights)"]
    Tier5 -- No --> Tier6{"Tier 6: Required Permission in Aggregated Set?"}
    Tier6 -- No --> Deny403_Missing["HTTP 403 Forbidden (Lacks Required Permission)"]
    Tier6 -- Yes --> Allow["HTTP 200 OK (Allowed)"]
```

### 3.1 Formal Precedence Rules

| Precedence Tier | Evaluation Stage | Condition | Outcome / Enforcement |
| :---: | :--- | :--- | :--- |
| **Tier 1** | **Explicit Revocation** | `user.get("is_operator") is False` | **Immediate HTTP 403 Forbidden.** Overrides all roles and permissions. An operator explicitly marked inactive/revoked cannot perform any baseline mutation. |
| **Tier 2** | **Role Legitimacy** | Any role $\notin \text{ROLE\_PERMISSIONS\_CATALOG}$ | **Immediate HTTP 403 Forbidden.** If a user presents an unrecognized role (e.g. `role: "contractor"`), the request fails closed immediately, even if a valid `permissions` list is also supplied. Ambiguous role provenance is rejected. |
| **Tier 3** | **Role Mapping** | Recognized roles $\in \text{ROLE\_PERMISSIONS\_CATALOG}$ | Permissions corresponding to the role are loaded into `user_permissions`. Roles with empty permissions (`viewer`, `guest`) yield `set()`. |
| **Tier 4** | **Explicit Permissions Claim** | `user.get("permissions")` | If present, must be list/set/tuple of strings (malformed types raise HTTP 403). Valid string permissions are unioned into `user_permissions`. |
| **Tier 5** | **Zero Claims Guard** | `raw_role is None and raw_perms is None` | **Immediate HTTP 403 Forbidden.** An authenticated user with identity but zero authorization claims fails closed. |
| **Tier 6** | **Positive Permission Gate** | `required_permission in user_permissions` | Exact string match required. If the specific permission is absent, **HTTP 403 Forbidden** is raised. |

### 3.2 Conflict Resolution Scenarios
- **Scenario A (Viewer role with explicit promote claim):**
  - User: `{"username": "auditor", "role": "viewer", "permissions": ["baseline:promote"]}`
  - Resolution: Tier 2 passes (viewer recognized). Tier 3 adds $\emptyset$. Tier 4 adds `{"baseline:promote"}`. Resulting set: `{"baseline:promote"}`. Calling `/promote` succeeds (200); calling `/deactivate` or `/candidate` fails (403).
- **Scenario B (Rogue role with full permissions):**
  - User: `{"username": "attacker", "role": "super_admin_custom", "permissions": ["baseline:promote", "baseline:deactivate"]}`
  - Resolution: Tier 2 fails closed immediately (`HTTP 403 Forbidden: unknown role 'super_admin_custom'`). Unverified role claims prevent authorization regardless of permissions claim.
- **Scenario C (Deactivator attempting promotion):**
  - User: `{"username": "ops", "role": "deactivator"}`
  - Resolution: Role maps strictly to `{"baseline:deactivate"}`. Calling `/deactivate` succeeds (200); calling `/promote` fails closed (`HTTP 403 Forbidden: lacks required permission 'baseline:promote'`).

---

## 4. Read-Only Endpoints Access Policy & Threat Assessment

### 4.1 Endpoint Inventory & Operational Classification
The three read-only baseline endpoints in `router.py` are:
1. `POST /workspaces/{workspace_id}/harness/baseline/validate`
2. `GET /workspaces/{workspace_id}/harness/baseline/active`
3. `GET /workspaces/{workspace_id}/harness/baseline/history`

### 4.2 Threat Assessment & Information Disclosure Risk
While these endpoints execute zero mutations to SQLite tables and zero filesystem writes (as proven by `test_auth_11_readonly_validation_does_not_mutate_sqlite_state`), they expose operational telemetry:
- Candidate CCBH-1 snapshot hashes and integrity scores.
- Historical revision numbers, operator identities (`promoted_by`, `created_by`), and promotion timestamps.
- Telemetry drift findings, URNs, and severity classifications.
- Cryptographic evidence digests.

### 4.3 Two-Tier Deployment Access Policy
To balance local developer ergonomic velocity with enterprise multi-tenant security, the authoritative access policy is defined as:

| Deployment Profile | Access Policy | Rationale & Enforcement |
| :--- | :--- | :--- |
| **Local Standalone Console** (`DeploymentProfile.LOCAL` on `127.0.0.1:8765`) | **Local Public (Unrestricted on Loopback)** | Cockpit runs as a single-tenant desktop tool on the engineer's workstation. Loopback binding (`127.0.0.1`) ensures zero network exposure outside the host. Local UI dashboard components require uninhibited read access to render baseline health without requiring complex local token management. |
| **Networked / Enterprise Console** (`DeploymentProfile.SERVER`, `SELF_HOSTED`, `CLOUD`) | **Authenticated Reader Restricted** (`baseline:read`) | When exposed over a network or shared among teams, access to `/validate`, `/active`, and `/history` must require authentication (`get_current_actor`) and the read permission claim `baseline:read` to prevent network reconnaissance and infrastructure topology leakage. |

---

## 5. Test Inventory Arithmetic Reconciliation ($98 \to 108$)

### 5.1 The Arithmetic Proof
In the transition from Phase H2.5-D.1 to Phase H2.5-D.1-A:
- **Baseline in D.1:** 32 tests in `test_phase_h2_5_baseline_lifecycle.py`.
- **Test Superseded:** Exactly **1 test** (`test_api_authenticated_unauthorized_operator_forbidden`) was removed because it tested the deprecated denylist logic (`role in {"viewer", ...}`).
- **Targeted Tests Added:** Exactly **11 granular security tests** (`test_auth_1` through `test_auth_11`) were added to implement the fail-closed positive authorization specification.
- **Mathematical Calculation:**
  $$\text{H2.5 Test Count} = 32 - 1 + 11 = \mathbf{42}$$
  $$\text{Domain G Total} = 9 (\text{H1}) + 7 (\text{H2.1}) + 23 (\text{H2.2}) + 15 (\text{H2.3}) + 12 (\text{H2.4}) + 42 (\text{H2.5}) = \mathbf{108}$$

### 5.2 Full Name-by-Name Audit of the 42 Lifecycle Tests

#### Retained Pre-Existing Tests (31 Tests)
1. `test_full_12_case_determinism_matrix`
2. `test_missing_top_level_field_rejected`
3. `test_invalid_collection_type_rejected`
4. `test_duplicate_scoped_edge_id_rejected`
5. `test_duplicate_scoped_resource_id_rejected`
6. `test_matched_count_mismatch_rejected`
7. `test_raw_float_forbidden`
8. `test_urn_digest_7_step_canonical_encoding`
9. `test_atomic_promotion_transaction_commit_success`
10. `test_atomic_promotion_transaction_rollback_and_connection_invalidation`
11. `test_atomic_promotion_transaction_connection_checkout_failure`
12. `test_atomic_promotion_transaction_commit_failure`
13. `test_atomic_promotion_transaction_sqlite_busy_lock_timeout`
14. `test_promotion_mutex_busy_error`
15. `test_legacy_h1_fingerprint_predicate`
16. `test_monotonic_revision_sequencing_strictly_revision_3`
17. `test_full_baseline_lifecycle_candidate_to_promotion`
18. `test_gating_blocks_confirmed_critical_drift`
19. `test_drift_acceptance_allows_high_drift_promotion`
20. `test_expired_acceptance_record_blocks_promotion`
21. `test_api_baseline_lifecycle_endpoints`
22. `test_api_unauthenticated_request_rejected`
23. `test_api_spoofed_headers_ignored_and_rejected`
24. `test_legacy_h1_fingerprint_strict_hex_validation`
25. `test_monotonic_revision_sequencing_beyond_revision_3`
26. `test_single_active_baseline_invariant`
27. `test_stale_evidence_digest_blocks_promotion`
28. `test_evidence_acknowledgment_digest_mismatch_blocks_promotion`
29. `test_acceptance_record_severity_shift_blocks_promotion`
30. `test_acceptance_record_confidence_shift_blocks_promotion`
31. `test_hash_tampering_and_payload_mutation_blocks_promotion`

#### Superseded / Removed Test (1 Test)
- `test_api_authenticated_unauthorized_operator_forbidden` *(Replaced by tests 32–42)*

#### New Targeted Positive Authorization Tests (11 Tests)
32. `test_auth_1_unauthenticated_request_rejected`
33. `test_auth_2_explicit_authorized_operator_allowed`
34. `test_auth_3_viewer_role_rejected_with_403`
35. `test_auth_4_unknown_role_rejected_with_403`
36. `test_auth_5_missing_role_and_permission_rejected_with_403`
37. `test_auth_6_malformed_authorization_claims_rejected_with_403`
38. `test_auth_7_spoofed_headers_never_grant_authorization`
39. `test_auth_8_candidate_creation_without_permission_rejected_with_403`
40. `test_auth_9_promotion_permission_does_not_grant_deactivation`
41. `test_auth_10_deactivation_permission_does_not_grant_promotion`
42. `test_auth_11_readonly_validation_does_not_mutate_sqlite_state`

---

## 6. Full Domain G Test Execution Verification

All 108 tests execute and pass cleanly:

```
=================================== Domain G Test Execution ===================================
backend/tests/test_phase_h1_harness_mapping.py            9 PASSED
backend/tests/test_phase_h2_http_extraction.py            7 PASSED
backend/tests/test_phase_h2_db_extraction.py             23 PASSED
backend/tests/test_phase_h2_env_extraction.py            15 PASSED
backend/tests/test_phase_h2_unified_classifier.py        12 PASSED
backend/tests/test_phase_h2_5_baseline_lifecycle.py      42 PASSED
------------------------------------------------------------------------------------------------
Total Tests:                                            108 PASSED (100% SUCCESS)
Execution Duration:                                      31.54s
Regressions / Failures:                                  0
================================================================================================
```

---

## 7. Strict Read-Only Verification Summary

- **Zero application code changes:** Verified read-only turn.
- **Zero schema alterations:** SQLite schema unaltered.
- **Zero production mutations:** Live database `.cockpit_data/cockpit.sqlite3` retains exactly Revisions 1 and 2.
- **Zero repository mutations:** Managed repositories in `C:\laragon\www\*` remain strictly unaltered.

Gate **H2.5-D.1-A.1** is **CLOSED & VERIFIED**. The authorization trust boundary and mathematical test inventory are definitively locked.
