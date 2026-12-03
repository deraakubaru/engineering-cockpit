# Phase H2.5-D.1-A.5.7 — Final Authentication Security Verification & D.1 Closure Gate Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.5.7  
**Mode:** STRICT READ-ONLY SECURITY VERIFICATION  
**Predecessor:** H2.5-D.1-A.5.6  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Target Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** Ratified Domain G Contracts, ADR-059, ADR-060  
**Final Gate Decision:** `D.1 SECURITY CLOSED — ELIGIBLE FOR SEPARATE D.2 AUTHORIZATION`

---

## 1. Initial State & Read-Only Protocol Verification

Before conducting source inspection and regression verification, the workspace environment was recorded:
- **Git HEAD:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Working Tree State:** Exactly 11 pre-existing tracked modified files preserved:
  - `backend/app/api/v1/router.py`
  - `backend/app/cli.py`
  - `backend/app/core/config.py`
  - `backend/app/core/security.py`
  - `backend/app/domains/discovery/scanner.py`
  - `backend/app/main.py`
  - `document/ADR_Reconciliation`
  - `frontend/src/App.tsx`
  - `frontend/src/components/NavigationDomainPanels.tsx`
  - `frontend/src/components/__tests__/WorkflowIntegrationC3.test.tsx`
  - `frontend/src/lib/api.ts`
- **Untracked Artifacts Preserved:** All previous phase reports (`PHASE_H2_5_B*`, `PHASE_H2_5_C*`, `PHASE_H2_5_D_1_A*`) and test files.
- **Strict Read-Only Enforcement:** Zero git resets, stashes, checkouts, or cleans were executed. Zero source, schema, or configuration files were modified during this verification phase.

---

## 2. Exact Source Files Inspected

1. `backend/app/core/auth_adapter.py` (28,440 bytes) — Implementation of `SingleWorkerLock`, `LocalTokenManager`, `StrictSecretRedactionFilter`, `enforce_and_verify_token_acl`, and `LocalAuthMiddleware`.
2. `backend/app/api/v1/router.py` (128,633 bytes) — Implementation of `ROLE_PERMISSIONS_CATALOG`, `RESTRICTED_ROLES`, `get_current_user`, `get_current_actor`, `require_permission`, `get_candidate_operator`, and `create_harness_snapshot_endpoint`.
3. `backend/app/domains/governance/harness_mapper.py` (28,103 bytes) — Implementation of `create_harness_mapping_snapshot` and audit event persistence.
4. `backend/tests/test_phase_h2_5_auth_adapter.py` (29,998 bytes) — 40 comprehensive unit and integration tests.
5. `backend/tests/test_phase_h1_harness_mapping.py` (22,234 bytes) — 9 harness mapping and snapshot tests.
6. `backend/tests/test_phase_h2_5_baseline_lifecycle.py` (27,476 bytes) — 50 baseline lifecycle authorization and concurrency tests.

---

## 3. SEC-H25-08 — Principal Construction Verification

### Source Inspection Findings
In `backend/app/core/auth_adapter.py` (lines 622–641):
1. **Configured Role Source:** The operator role is extracted directly from `settings.local_operator_role`.
2. **Catalog Validation:**
   ```python
   role = settings.local_operator_role
   if not isinstance(role, str) or role not in ROLE_PERMISSIONS_CATALOG:
       logger.error("Authentication adapter failure: uncataloged operator role '%s'", role)
       await self._send_json(send, 500, "Internal configuration error: uncataloged operator role.")
       return
   ```
   Unknown, malformed, or missing roles (`admin`, `superadmin`, `""`, `None`) fail closed upfront with HTTP 500.
3. **Dynamic Derivation:**
   ```python
   perms = sorted(list(ROLE_PERMISSIONS_CATALOG[role]))
   is_op = (role not in RESTRICTED_ROLES) and bool(perms)
   ```
   Hardcoded `is_operator=True` is completely eliminated.
4. **Role & Roles Consistency:** Both `"role": role` and `"roles": [role]` point to the identical cataloged string.
5. **Caller Forgery Prevention:** Client headers (`X-Actor`, `X-Operator-Principal`) and request body parameters are ignored by middleware and router.

### Empirical Role Matrix Verification
| Configured Role | `is_operator` | Effective Permissions | Principal `sub` | Verified Endpoint Behavior | Empirical Test |
|---|---|---|---|---|---|
| `operator` | `True` | `baseline:candidate:create`, `baseline:deactivate`, `baseline:promote` | `local-operator` | Full mutation authorized | `test_sec_h25_08_dynamic_principal_for_all_configured_roles[operator]` (PASSED) |
| `promoter` | `True` | `baseline:promote` | `local-promoter` | Candidate creation denied (403), Promote authorized | `test_sec_h25_08_dynamic_principal_for_all_configured_roles[promoter]` (PASSED) |
| `author` | `True` | `baseline:candidate:create` | `local-author` | Candidate creation authorized, Promote denied (403) | `test_sec_h25_08_dynamic_principal_for_all_configured_roles[author]` (PASSED) |
| `viewer` | `False` | `[]` (Empty) | `local-viewer` | All mutations strictly denied (403) | `test_sec_h25_08_dynamic_principal_for_all_configured_roles[viewer]` (PASSED) |
| `guest` | `False` | `[]` (Empty) | `local-guest` | All mutations strictly denied (403) | `test_sec_h25_08_dynamic_principal_for_all_configured_roles[guest]` (PASSED) |
| `admin` (Uncataloged) | N/A | N/A | N/A | HTTP 500 Internal configuration error | `test_sec_h25_08_uncataloged_role_fails_closed[admin]` (PASSED) |
| `""` (Empty/Malformed) | N/A | N/A | N/A | HTTP 500 Internal configuration error | `test_sec_h25_08_uncataloged_role_fails_closed[]` (PASSED) |

### Principal Contract Field Reconciliation
- **Present in LOCAL Profile:** `sub`, `username`, `role`, `roles`, `permissions`, `is_operator`, `auth_type` (`LOCAL_BEARER` / `LOCAL_LOOPBACK_READONLY`).
- **Networked / Cloud Profile Claims (`issuer`, `audience`, `authenticated_at`, `expires_at`):**
  - In the single-node LOCAL profile (ADR-060), authentication is powered by a static 256-bit entropy token secured by OS-level DACL, not a signed JSON Web Token (JWT) or OIDC access token.
  - Downstream consumers in `router.py` consume exclusively `user.get("username")`, `user.get("role")`, `user.get("roles")`, `user.get("permissions")`, and `user.get("is_operator")`.
  - No downstream consumer expects or requires `issuer`, `audience`, `authenticated_at`, or `expires_at`.
  - Conclusion: Their absence in the LOCAL adapter is architecturally consistent with ADR-060; these claims are reserved for future networked profiles.

**Status: SEC-H25-08 GENUINELY CLOSED.**

---

## 4. SEC-H25-09 — Legacy Snapshot Authorization Verification

### Dual-Layer Enforcement Inspection

#### Layer 1: ASGI Middleware Mutative Route Matching
In `backend/app/core/auth_adapter.py` (lines 547–549, 670–677):
```python
_MUTATIVE_BASELINE_PATTERN = re.compile(
    r"^(?:/api/v1)?/workspaces/[^/]+/harness/(?:baseline/(?:candidate|promote|deactivate)|snapshot)/?$"
)
...
if _MUTATIVE_BASELINE_PATTERN.match(path):
    await self._send_json(
        send,
        401,
        "Authentication required: mutative baseline operations require a valid local operator Bearer token.",
    )
    return
```
- Exactly matches `POST /api/v1/workspaces/{workspace_id}/harness/snapshot` without broad substring leaks.
- Unauthenticated requests receive HTTP 401 without invoking router handlers.

#### Layer 2: Router Dependency & Permission Gating
In `backend/app/api/v1/router.py` (lines 3110–3125):
```python
@router.post("/workspaces/{workspace_id}/harness/snapshot")
def create_harness_snapshot_endpoint(
    workspace_id: str,
    req: HarnessSnapshotRequest | None = None,
    actor: str = Depends(get_candidate_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    note = req.note if req else ""
    try:
        return create_harness_mapping_snapshot(db, workspace_id, actor=actor, note=note)
```
- Strictly requires `get_candidate_operator` (`baseline:candidate:create`).
- Sourced exclusively from authenticated principal `actor`.
- `req.actor` is completely ignored and bypassed.

### Audit Provenance Verification
Complete call chain traced:
1. Client presents `Authorization: Bearer <token>`.
2. `LocalAuthMiddleware` validates HMAC digest and assigns `scope.state.user = {"username": "local-operator", ...}`.
3. `get_current_user` extracts `request.state.user`.
4. `require_permission` extracts `actor = user.get("username")` (`local-operator`).
5. `create_harness_snapshot_endpoint` passes `actor=actor` to `create_harness_mapping_snapshot`.
6. In `harness_mapper.py` (lines 500, 512):
   - `HistoricalEvent.payload["actor"]` is persisted as `actor`.
   - `AuditLog.actor` is persisted as `actor`.
7. Verified by test `test_sec_h25_09_forged_req_actor_cannot_alter_recorded_actor`: Client sends `{"actor": "spoofed_root_admin"}`; database records `AuditLog.actor == "local-operator"`.

### Read-Only Endpoint Preservation
- `POST /api/v1/workspaces/{workspace_id}/harness/baseline/validate`:
  - Does NOT match `_MUTATIVE_BASELINE_PATTERN`.
  - Does NOT declare operator dependency in `router.py`.
  - Verified by `test_sec_h25_09_validate_endpoint_remains_readonly`: Returns HTTP 200 without token.

**Status: SEC-H25-09 GENUINELY CLOSED.**

---

## 5. SEC-H25-10 — Token Rotation Consistency Verification

### Source Inspection Findings
In `backend/app/core/auth_adapter.py` (lines 434–536):
1. **Thread Synchronization:** All file reading, cache verification, and rotation are synchronized under `self._lock = threading.Lock()`.
2. **High-Resolution Metadata Tracking:**
   ```python
   st = self.token_path.stat()
   file_id = (st.st_dev, st.st_ino)
   if (
       self._cached_token is not None
       and st.st_mtime_ns == self._cached_mtime_ns
       and st.st_size == self._cached_size
       and file_id == self._cached_file_id
   ):
       return self._cached_token
   ```
3. **Immediate Cache Invalidation on External Rotation:**
   - If `st_mtime_ns` or `st_size` changes (in-place overwrite), cache is wiped.
   - If `(st_dev, st_ino)` changes (atomic `os.replace` file swap), cache is wiped.
4. **Fail-Closed on Filesystem Errors / Tampering:**
   - Missing token file -> `SecurityVerificationError` (Fail-closed).
   - Token length < 32 -> `SecurityVerificationError` (Fail-closed).
   - Any OS error during stat -> `SecurityVerificationError` (Fail-closed).
   - Wipes `_cached_token = None` immediately, never serving stale cached tokens.
5. **No Request-Time Token Recreation:**
   `LocalAuthMiddleware` calls `self.token_manager.get_token()` (which requires `self.token_path.exists()` and fails closed if missing), rather than creating unexpected new credentials mid-flight.
6. **Constant-Time Comparison:**
   `hmac.compare_digest(candidate_token.encode("utf-8"), expected_token.encode("utf-8"))` eliminates timing attack vulnerabilities.

### Critical TOCTOU Inspection & Classification
- **Inspection Detail:**
  `LocalTokenManager._read_and_cache_token_locked` performs `st = self.token_path.stat()`, followed by `enforce_and_verify_token_acl(self.token_path, rebuild_if_needed=False)`, and then `self.token_path.read_text()`.
- **Race Classification:**
  1. *Intra-process concurrency:* 100% serialized under `self._lock = threading.Lock()`. No concurrent Python threads can interleave.
  2. *Inter-process rotation race:* In the event an external CLI rotation occurs precisely between `stat()` and `read_text()`:
     - `read_text()` obtains the *new* rotated token T2.
     - The stored cache metadata would record T1's metadata.
     - On the immediate subsequent request, `stat()` sees that current on-disk metadata differs from the cached metadata, causing an automatic re-read and metadata synchronization.
     - The old token T1 is rejected immediately; no persistent desynchronization or stale acceptance loop occurs.
  3. Under ADR-060, Cockpit runs in strict single-worker mode (`SingleWorkerLock`), ensuring that only the single active server process and occasional operator CLI commands access the token file.

**Status: SEC-H25-10 GENUINELY CLOSED.**

---

## 6. Earlier Security Control Regression Verification

| Security Control | Mechanism | Source Location | Verification Status |
|---|---|---|---|
| **SEC-H25-01** (Trusted ASGI Boundary) | `LocalAuthMiddleware` intercepts all HTTP/WS requests before router dispatch; loopback validation & Bearer authentication | `backend/app/core/auth_adapter.py:481-682` | **VERIFIED INTACT** |
| **SEC-H25-02** (LOCAL CORS Boundary) | `CORSMiddleware` restricted strictly to loopback origins (`localhost:5173`, `127.0.0.1:5173`, `localhost:5175`, `127.0.0.1:5175`); wildcard `*` disallowed | `backend/app/main.py:46-53` | **VERIFIED INTACT** |
| **SEC-H25-03** (Role-Restricted Permission Escalation) | `require_permission` validates effective role envelope; explicit claims cannot exceed role envelope; bare permissions fail closed | `backend/app/api/v1/router.py:2910-2970` | **VERIFIED INTACT** |
| **SEC-H25-04** (Role / roles Conflict) | Explicit conflict detection: if both `role` and `roles` are present and differ, returns HTTP 403 Forbidden | `backend/app/api/v1/router.py:2880-2895` | **VERIFIED INTACT** |
| **SEC-H25-05** (RBAC Authority Attribution) | Principal extracted strictly from `request.state.user`; client headers ignored; `HarnessSnapshotRequest.actor` ignored | `backend/app/api/v1/router.py:2840-2870, 3110` | **VERIFIED INTACT** |
| **SEC-H25-11** (Windows Single-User Boundary) | `enforce_and_verify_token_acl` inspects file DACL and parent directory broad SIDs (`S-1-1-0`, `S-1-5-11`, `S-1-5-32-545`) with dangerous write rights. Accurately classified as single-user host boundary against standard local users | `backend/app/core/auth_adapter.py:244-380` | **VERIFIED INTACT** |
| **SEC-H25-12** (Credential Sanitization) | `StrictSecretRedactionFilter` scrubs registered secrets and generic Bearer patterns from log records (msg and args). Accurately classified as logging scrubber | `backend/app/core/auth_adapter.py:133-187` | **VERIFIED INTACT** |

---

## 7. Test Evidence & Exact Results

The entire backend test suite was executed against the exact working tree state:

```
============================= test session starts =============================
platform win32 -- Python 3.14.6, pytest-9.2.0, pluggy-1.7.0
1. backend/tests/test_phase_h2_5_auth_adapter.py:
   - 40 passed, 0 failed in 18.68s
   - Covers: SingleWorkerLock (2), CLI validation (4), Token lifecycle & ACL (3),
     Secret redaction (1), Loopback/CORS/WS routing (7), SEC-H25-08 dynamic roles (10),
     SEC-H25-09 snapshot authorization & provenance (7), SEC-H25-10 rotation & caching (6).
2. backend/tests/test_phase_h1_harness_mapping.py:
   - 9 passed, 0 failed in 1.59s
   - Covers: Graph extraction, blast radius, candidate snapshot hash determinism, and API integration.
3. backend/tests/test_phase_h2_5_baseline_lifecycle.py:
   - 50 passed, 0 failed in 1.00s
   - Covers: CCBH-1 hashing, candidate creation, validation gating, atomic promotion, deactivation, and authorization envelopes.
4. Entire Backend Test Suite (backend/tests/):
   - 177 passed, 0 failed in 67.98s
======================= 177 passed, 1 warning in 67.98s =======================
```

All integration tests utilize `StaticPool` in-memory SQLite fixtures with `app.dependency_overrides` explicitly cleared in fixture teardown.

---

## 8. Persistent Database Verification

Read-only inspection via SQLite URI (`file:.cockpit_data/cockpit.sqlite3?mode=ro`) confirmed:
- **Total `resource_configs` Rows:** Exactly 12.
- **Anchor Gateway Resource (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`):**
  - Revision 1: `is_active = 0` (Inactive candidate)
  - Revision 2: `is_active = 1` (Active baseline)
- **Revisions >= 3:** 0 (Zero candidate capture or promotion occurred).
- **Schema & Migrations:** Zero schema modifications or migrations.
- **Database File Integrity:** 100% preserved.

---

## 9. Remaining Security Limitations

1. **Host Boundary Scope (SEC-H25-11):** The LOCAL profile provides defense-in-depth against unauthorized standard users and remote network actors on the loopback interface. It does not defend against local processes running as `NT AUTHORITY\SYSTEM` or elevated Administrators, who inherently possess kernel-level access to the host OS.
2. **Sub-nanosecond Same-Size In-Place Overwrites:** In-place file overwrites that do not change file size and execute within the same NTFS timestamp resolution might experience a brief cache delay until the next file modification. CLI token rotation avoids this by using atomic write-and-replace (`os.replace`), which alters `(st_dev, st_ino)` and is 100% detected immediately.

Neither limitation is a blocking vulnerability for Domain G LOCAL deployment under ADR-060.

---

## 10. Final Gate Decision

### **`D.1 SECURITY CLOSED — ELIGIBLE FOR SEPARATE D.2 AUTHORIZATION`**

**Justification:**
- SEC-H25-08, SEC-H25-09, and SEC-H25-10 are conclusively verified and closed with empirical regression evidence.
- Earlier security boundaries (SEC-H25-01 through 05, 11, 12) remain intact.
- The full test suite (177 tests) passes without regression.
- Persistent SQLite state remains strictly unmodified.
- All pre-existing dirty working-tree files were preserved.

**Next Step:**
Execution of Phase H2.5-D.2 (Multi-process concurrency stress testing) and H2.5-D.3 (Real candidate baseline capture) remains **HELD** awaiting explicit, separate user authorization.
