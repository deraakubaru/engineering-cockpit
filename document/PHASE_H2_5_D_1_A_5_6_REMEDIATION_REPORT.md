# Phase H2.5-D.1-A.5.6 — Authentication Principal, Legacy Snapshot Authorization & Token Revocation Remediation Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.5.6  
**Mode:** BOUNDED IMPLEMENTATION & REGRESSION VERIFICATION  
**Predecessor:** H2.5-D.1-A.5.5  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Target Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-059, ADR-060, Ratified Domain G Contracts  
**Execution Status:** `IMPLEMENTATION COMPLETE — READY FOR FINAL SECURITY VERIFICATION`

---

## 1. Initial State & Execution Protocol

Prior to applying any code mutations, the workspace state was recorded:
- **Git HEAD:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Tracked Dirty Files Preserved (11 files):**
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
- **Pre-existing Untracked Artifacts Preserved:** All H2.4/H2.5 documentation reports and test files.
- **Persistent Database:** `.cockpit_data/cockpit.sqlite3` recorded with 12 `resource_configs` rows and Anchor Gateway (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`) active at Revision 2.

---

## 2. Exact Files Modified & Created

### Permitted Modifications
1. `backend/app/core/auth_adapter.py`:
   - Updated `LocalTokenManager` to implement thread-synchronized, metadata-based cache invalidation tracking `st_mtime_ns`, `st_size`, and `(st_dev, st_ino)`.
   - Added `get_token()` fail-closed method to prevent unauthenticated token recreation during client request handling.
   - Updated `LocalAuthMiddleware` to derive principal claims dynamically from `settings.local_operator_role` and `ROLE_PERMISSIONS_CATALOG` (`is_operator = (role not in RESTRICTED_ROLES) and bool(perms)`).
   - Added uncataloged role fail-closed enforcement (HTTP 500).
   - Enforced `_MUTATIVE_BASELINE_PATTERN` matching both canonical candidate/promote/deactivate and legacy snapshot endpoints.
2. `backend/app/api/v1/router.py`:
   - Hoisted the Domain G authorization envelope definition block (`ROLE_PERMISSIONS_CATALOG`, `RESTRICTED_ROLES`, `get_current_user`, `get_current_actor`, `get_candidate_operator`, etc.) above `create_harness_snapshot_endpoint`.
   - Hardened `create_harness_snapshot_endpoint` with `actor: str = Depends(get_candidate_operator)`.
   - Eliminated client-supplied actor forgery by strictly ignoring `req.actor` and binding snapshot creation to the verified authenticated principal.
3. `backend/tests/test_phase_h1_harness_mapping.py`:
   - Updated `test_api_harness_endpoints` to supply an authenticated operator principal via `app.dependency_overrides[get_current_user]`.
4. `backend/tests/test_phase_h2_5_auth_adapter.py`:
   - Added 23 new comprehensive unit and integration tests covering SEC-H25-08, SEC-H25-09, and SEC-H25-10 (bringing suite total to 40 tests).

### Forbidden Files Check
- `backend/app/domains/governance/baseline_service.py`: **UNTOUCHED**
- `backend/app/domains/governance/canonical_hasher.py`: **UNTOUCHED**
- `backend/app/db/models.py`: **UNTOUCHED**
- Database schema / migrations: **UNTOUCHED**
- `.cockpit_data/cockpit.sqlite3`: **UNTOUCHED (Verified)**
- Managed repositories (`C:\laragon\www\*`): **UNTOUCHED**

---

## 3. SEC-H25-08 — Dynamic Operator Principal Remediation

### Architecture & Implementation
In `backend/app/core/auth_adapter.py`, Bearer token validation was decoupled from any hardcoded `is_operator=True` assumption:
```python
if hmac.compare_digest(candidate_token.encode("utf-8"), expected_token.encode("utf-8")):
    role = settings.local_operator_role
    if not isinstance(role, str) or role not in ROLE_PERMISSIONS_CATALOG:
        logger.error("Authentication adapter failure: uncataloged operator role '%s'", role)
        await self._send_json(send, 500, "Internal configuration error: uncataloged operator role.")
        return

    perms = sorted(list(ROLE_PERMISSIONS_CATALOG[role]))
    is_op = (role not in RESTRICTED_ROLES) and bool(perms)
    scope.setdefault("state", {})["user"] = {
        "sub": f"local-{role}",
        "username": f"local-{role}",
        "role": role,
        "roles": [role],
        "permissions": perms,
        "auth_type": "LOCAL_BEARER",
        "is_operator": is_op,
    }
    return await self.app(scope, receive, send)
```

### Verification Evidence Matrix
| Configured Role | `is_operator` | Effective Permissions | Principal `sub` | Endpoint Enforcement | Test Status |
|---|---|---|---|---|---|
| `operator` | `True` | `baseline:candidate:create`, `baseline:deactivate`, `baseline:promote` | `local-operator` | Authorized for candidate & snapshot creation | **PASSED** |
| `promoter` | `True` | `baseline:promote` | `local-promoter` | Denied for candidate & snapshot creation (HTTP 403) | **PASSED** |
| `author` | `True` | `baseline:candidate:create` | `local-author` | Authorized for candidate & snapshot creation | **PASSED** |
| `viewer` | `False` | `[]` (Empty) | `local-viewer` | Denied for all mutative operations (HTTP 403) | **PASSED** |
| `guest` | `False` | `[]` (Empty) | `local-guest` | Denied for all mutative operations (HTTP 403) | **PASSED** |
| `admin` (Uncataloged) | N/A | N/A | N/A | Rejected upfront with HTTP 500 (Fail-closed) | **PASSED** |
| `""` (Empty/Malformed) | N/A | N/A | N/A | Rejected upfront with HTTP 500 (Fail-closed) | **PASSED** |

---

## 4. SEC-H25-09 — Legacy Snapshot Authorization Remediation

### Architecture & Implementation
1. **Middleware Mutative Gating:**
   `_MUTATIVE_BASELINE_PATTERN` was defined and applied to all mutative HTTP methods (POST, PUT, PATCH, DELETE) lacking a Bearer token:
   ```python
   _MUTATIVE_BASELINE_PATTERN = re.compile(
       r"^(?:/api/v1)?/workspaces/[^/]+/harness/(?:baseline/(?:candidate|promote|deactivate)|snapshot)/?$"
   )
   ```
2. **Router Dependency Hardening:**
   In `backend/app/api/v1/router.py`:
   ```python
   @router.post("/workspaces/{workspace_id}/harness/snapshot")
   def create_harness_snapshot_endpoint(
       workspace_id: str,
       req: HarnessSnapshotRequest | None = None,
       actor: str = Depends(get_candidate_operator),
       db: Session = Depends(get_db),
   ) -> dict[str, Any]:
       """ADR-060: Create a deterministic candidate baseline snapshot of the harness relational graph."""
       note = req.note if req else ""
       try:
           return create_harness_mapping_snapshot(db, workspace_id, actor=actor, note=note)
       except BaselineBusyError as exc:
           raise HTTPException(status_code=409, detail=str(exc))
       except ValueError as exc:
           raise HTTPException(status_code=404, detail=str(exc))
   ```
3. **Actor Identity Integrity & Audit Provenance:**
   - Client-controlled `req.actor` is strictly ignored.
   - Sourced directly from `Depends(get_candidate_operator)` which resolves `user.get("username")` (`local-operator`, `local-author`).
   - Sourced into `create_harness_mapping_snapshot(..., actor=actor)` which records append-only entries in `AuditLog.actor` and `HistoricalEvent.payload["actor"]`.
4. **Read-Only Preservation:**
   - `/api/v1/workspaces/{workspace_id}/harness/baseline/validate` does not match `_MUTATIVE_BASELINE_PATTERN` and remains strictly unmutated read-only evaluation.

### Verification Evidence
- `test_sec_h25_09_unauthenticated_legacy_snapshot_rejected`: Returns HTTP 401 Unauthorized (**PASSED**).
- `test_sec_h25_09_operator_can_create_snapshot`: Returns HTTP 200, verifies `AuditLog.actor == "local-operator"` (**PASSED**).
- `test_sec_h25_09_author_can_create_snapshot`: Returns HTTP 200, verifies `AuditLog.actor == "local-author"` (**PASSED**).
- `test_sec_h25_09_promoter_cannot_create_snapshot`: Returns HTTP 403 Forbidden (**PASSED**).
- `test_sec_h25_09_restricted_roles_cannot_create_snapshot`: `viewer` and `guest` return HTTP 403 (**PASSED**).
- `test_sec_h25_09_forged_req_actor_cannot_alter_recorded_actor`: Client sends `{"actor": "spoofed_root_admin"}`; database records `AuditLog.actor == "local-operator"` (**PASSED**).
- `test_sec_h25_09_validate_endpoint_remains_readonly`: Returns HTTP 200 without token requirement (**PASSED**).

---

## 5. SEC-H25-10 — Immediate Token Rotation Invalidation Remediation

### Architecture & Implementation
`LocalTokenManager` was upgraded from static in-memory caching to thread-synchronized, high-resolution metadata tracking:
1. **Thread Synchronization:** All file and cache operations are locked under `threading.Lock()`.
2. **Metadata Tracking:** Records `st_mtime_ns`, `st_size`, and `(st_dev, st_ino)`.
3. **Detection of External Rotation & In-Place Overwrites:** If `token_file.stat()` indicates that `st_mtime_ns` or `st_size` changed, cache is wiped and re-verified.
4. **Detection of Atomic File Replacement:** If an external process replaces the file via `os.replace` (atomic file swap), `(st_dev, st_ino)` changes even if mtime jitter is 0ns.
5. **Fail-Closed on Corruption / Deletion:**
   - Missing file raises `SecurityVerificationError("Local token file at ... does not exist. Fail-closed.")`.
   - File length < 32 chars raises `SecurityVerificationError("... invalid or corrupted ...")`.
   - Wipes `_cached_token = None` immediately, never falling back to a stale token.
6. **No Request-Time Token Creation:** `LocalAuthMiddleware` calls `get_token()`, which rejects requests if the token file is deleted rather than creating an unexpected new token.

### Verification Evidence
- `test_sec_h25_10_token_rotation_invalidates_immediately_without_restart`: T1 accepted -> external disk rotation to T2 -> T1 rejected, T2 accepted without restart (**PASSED**).
- `test_sec_h25_10_missing_token_file_fails_closed`: File unlinked -> `get_token()` raises `SecurityVerificationError` and cache is cleared (**PASSED**).
- `test_sec_h25_10_invalid_token_file_fails_closed`: File truncated to short string -> `get_token()` raises `SecurityVerificationError` (**PASSED**).
- `test_sec_h25_10_concurrent_cache_refresh`: 50 concurrent reader threads under 8-worker thread pool maintain 100% token consistency (**PASSED**).
- `test_sec_h25_10_atomic_file_replacement_detected`: Atomic `os.replace` immediately detected via `(st_dev, st_ino)` change (**PASSED**).

---

## 6. Comprehensive Test Suite Matrix

```
============================= test session starts =============================
platform win32 -- Python 3.14.6, pytest-9.2.0, pluggy-1.7.0
1. backend/tests/test_phase_h2_5_auth_adapter.py:
   - 40 passed, 0 failed in 18.68s
2. backend/tests/test_phase_h1_harness_mapping.py:
   - 9 passed, 0 failed in 1.59s
3. backend/tests/test_phase_h2_5_baseline_lifecycle.py:
   - 50 passed, 0 failed in 1.00s
4. Entire Backend Test Suite (backend/tests/):
   - 177 passed, 0 failed in 67.98s
================================================================================
```

---

## 7. Persistent Database State Verification

Before and after verification confirmed zero mutation of `.cockpit_data/cockpit.sqlite3`:
- **Total `resource_configs` Rows:** Exactly 12.
- **Anchor Gateway Revisions (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`):**
  - Revision 1: `is_active = 0` (Inactive)
  - Revision 2: `is_active = 1` (Active Baseline)
- **Database File:** Untouched by all tests (all integration tests used `StaticPool` in-memory SQLite fixtures with dependency overrides cleared in teardown).

---

## 8. Remaining Limitations & Recommendations

1. **Sub-millisecond Rotation Race Boundary:** Under extreme multi-process concurrency on Windows NTFS, if an in-place write occurs at the exact same sub-nanosecond timestamp with identical file size, `st_mtime_ns` and `st_size` might not detect the change; however, atomic file replacement (`os.replace`) changes `(st_dev, st_ino)` and is 100% detected. CLI token rotation uses atomic write/replace.
2. **Phase H2.5-D.2 and H2.5-D.3 Status:** Remain strictly **HELD** pending Phase A.5.7 final security verification.

---

## 9. Gate Recommendation

**Status:** `IMPLEMENTATION COMPLETE — READY FOR FINAL SECURITY VERIFICATION`  
**Next Step:** Authorize Phase H2.5-D.1-A.5.7 (Final Read-Only Security Verification Gate).
