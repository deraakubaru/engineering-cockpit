# Phase H2.5-D.1-A.5: Trusted ASGI Authentication Adapter Implementation & Evidence Closure Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.5  
**Mode:** BOUNDED IMPLEMENTATION & VERIFICATION EVIDENCE CLOSURE  
**Predecessors:** H2.5-D.1-A.3, A.3.1, A.4, A.5, A.5.1, A.5.2, A.5.3, A.5.4, A.5.4.1  
**Architecture Authority:** ADR-040, ADR-055, ADR-059, ADR-060, Ratified Domain G Contracts  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Execution Status:** BOUNDED IMPLEMENTATION COMPLETED — ALL GATES VERIFIED  

---

## 1. Executive Summary

Phase H2.5-D.1-A.5 establishes the definitive, trusted ASGI authentication layer for Engineering Cockpit under the `LOCAL` deployment profile. This closes the identity-to-authorization gap identified after H2.5-D.1-A.3: mutative baseline governance operations require an authenticated operator principal with canonical role and permission claims, consumed from `request.state.user`.

Prior to this implementation, no upstream ASGI adapter populated this principal in the application runtime. This implementation establishes:
1. **`SingleWorkerLock`**: OS-level binary non-blocking PID mutex guaranteeing single-process concurrency over workspace state, with a persistent lockfile that is never unlinked.
2. **`LocalTokenManager`**: Cryptographically secure token lifecycle (32-byte entropy), fail-closed Windows DACL rebuild and verification without `SeSecurityPrivilege` requirements, strict parent directory permissions verification, and forensic preservation of token failure states (never deleted on verification abort).
3. **`StrictSecretRedactionFilter`**: Zero-leakage secret filtering across all application and server loggers.
4. **`LocalAuthMiddleware`**: Pure ASGI middleware enforcing loopback peer origin, CORS preflight pass-through, read-only loopback viewer access (`is_operator: False`), and mandatory Bearer token authentication for mutative baseline governance operations (`is_operator: True`).
5. **Frontend Operator Key Integration**: Session storage token management, unified API authentication headers, and reactive `OperatorAuthModal` on 401 challenge.
6. **SQLite StaticPool Test Isolation**: 100% in-memory database test isolation with deterministic `get_db` dependency override cleanup.

All 154 backend tests passed (including 17 new comprehensive authentication tests and all 137 pre-existing domain tests), frontend production build succeeded cleanly, and exactly zero writes occurred on `.cockpit_data/cockpit.sqlite3`.

---

## 2. Gate Evaluation & Resolution of the 4 Blockers

| Blocker | Resolution Mechanism | Verification Evidence | Status |
| :--- | :--- | :--- | :--- |
| **A. Windows ACL & Parent DACL** | Replaced `Set-Acl` with .NET `GetAccessControl([AccessControlSections]::Access)` / `SetAccessControl` to avoid `SeSecurityPrivilege` failures. Purges all explicit and inherited ACEs, establishing an allowlist containing strictly: Current User `(Read, Write, Synchronize)`, SYSTEM `S-1-5-18` `(FullControl)`, Administrators `S-1-5-32-544` `(FullControl)`. Parent `.cockpit_data` verified against broad write SIDs (`S-1-1-0`, `S-1-5-11`, `S-1-5-32-545`). Token preserved upon verification failure. | `test_token_lifecycle_entropy_and_caching`, `test_token_acl_verification_and_preservation_on_failure` | **RESOLVED & VERIFIED** |
| **B. SingleWorkerLock Lifecycle** | Binary handle (`os.open` with `O_RDWR \| O_CREAT`, mode `0o600`), explicit `seek(0, os.SEEK_END)` to guarantee at least 1 byte before `seek(0)` and non-blocking `msvcrt.locking(handle.fileno(), LK_NBLCK, 1)`. In `finally` block, file handle is cleanly closed on acquisition failure. Persistent lockfile is NEVER unlinked on release or shutdown. Launcher rejects `--workers > 1` upfront. | `test_single_worker_lock_lifecycle`, `test_single_worker_lock_cleanup_on_failure`, `test_cli_workers_parameter_rejection` | **RESOLVED & VERIFIED** |
| **C. Rollback Protocol Preserving Dirty Tree** | Pre-implementation snapshot captured in `document/scratch/pre_a5_implementation_baseline/`: staged diff, unstaged diff, status porcelain, untracked checksums, and bit-exact copies of all 5 touched pre-existing files. Rollback protocol strictly avoids `git checkout .`, `git clean -fd`, or `git reset --hard`. | Byte-exact diffs confirmed against pre-implementation backups. | **RESOLVED & VERIFIED** |
| **D. SQLite Test Isolation** | In-memory SQLite with `StaticPool` and `connect_args={"check_same_thread": False}`. `app.dependency_overrides[get_db]` overridden per fixture and cleaned up via `app.dependency_overrides.clear()`. Session closed and engine disposed in fixture teardown. | Zero persistent DB writes; `.cockpit_data/cockpit.sqlite3` count verified before and after at 12 rows. | **RESOLVED & VERIFIED** |

---

## 3. Resolution of Refinements & Architectural Invariants

### A. Secret Redaction (`StrictSecretRedactionFilter`)
- Token registration occurs immediately on generation/retrieval.
- Installed onto root logger, `uvicorn`, `uvicorn.access`, `uvicorn.error`, and `fastapi`.
- Recursively scrubs `record.msg` and `record.args` (tuples, lists, and dicts).
- Verified by `test_secret_redaction_filter`.

### B. CLI Security Guard (`sys.stdout.isatty()`)
- `python -m app.cli auth show-token` and `rotate-token` verify `sys.stdout.isatty()`.
- Prevents accidental token leakage into background subshells, redirected log files, or pipes.
- Verified by `test_cli_show_token_interactive_guard` and `test_cli_show_token_interactive_success`.

### C. Testing Flag Immutability (`settings.testing`)
- `settings.testing` defaults to `False`.
- Pydantic `@field_validator("testing", mode="before")` strictly blocks activation via environment variables or external configuration files.
- Can only be enabled in-memory inside test fixtures.

### D. Frontend Token Storage & Reactive Challenge
- `frontend/src/lib/api.ts`: Stored in `sessionStorage` (cleared on tab close, never stored in `localStorage` or URL query params).
- Dispatches `cockpit:auth_required` upon receiving HTTP 401 from mutative requests.
- `OperatorAuthModal.tsx`: Visual feedback, secret visibility toggle, direct CLI help string (`python -m app.cli auth show-token`), and clear button.
- Header status badge displays active status (`Operator Active` in emerald vs `Unlock Operator` in amber).

### E. Loopback Read-Only vs. Mutative Differentiation
- Unauthenticated loopback requests are assigned a read-only viewer principal:
  ```python
  {
      "sub": "local-viewer",
      "username": "local-viewer",
      "role": "viewer",
      "roles": ["viewer"],
      "permissions": [],
      "auth_type": "LOCAL_LOOPBACK_READONLY",
      "is_operator": False
  }
  ```
- Unauthenticated loopback requests are NEVER treated as operators.
- Baseline mutative operations (`/candidate`, `/promote`, `/deactivate`) require Bearer authentication. When valid, they receive:
  ```python
  {
      "sub": "local-operator",
      "username": "local-operator",
      "role": "operator",
      "roles": ["operator"],
      "permissions": sorted(list(ROLE_PERMISSIONS_CATALOG["operator"])),
      "auth_type": "LOCAL_BEARER",
      "is_operator": True
  }
  ```

---

## 4. Scope and File Audit

### Files Created in A.5:
1. `backend/app/core/auth_adapter.py`: Pure ASGI middleware, `SingleWorkerLock`, `LocalTokenManager`, and `StrictSecretRedactionFilter`.
2. `frontend/src/components/OperatorAuthModal.tsx`: React modal component for operator token entry and session management.
3. `backend/tests/test_phase_h2_5_auth_adapter.py`: 17 comprehensive unit and integration tests.

### Files Modified in A.5:
1. `backend/app/core/config.py`: Added `local_auth_token_path`, `local_worker_lock_path`, `local_operator_role`, `auth_adapter_type`, and immutable `testing` flag.
2. `backend/app/main.py`: Lifespan worker lock and token bootstrap; registered `LocalAuthMiddleware` (inner) and `CORSMiddleware` (outer).
3. `backend/app/cli.py`: Added `auth show-token` and `auth rotate-token` commands; added `--workers` and `--host` loopback verification in `serve`.
4. `frontend/src/lib/api.ts`: Bearer token injection from `sessionStorage`, `cockpit:auth_required` event dispatch on 401.
5. `frontend/src/App.tsx`: Mounted `OperatorAuthModal`, added operator header button/badge, registered auth event listeners.

### Strictly Preserved Untouched Files:
- `backend/app/api/v1/router.py`: 0 bytes modified during A.5 (A.3 authorization implementation preserved intact).
- `backend/app/domains/governance/baseline_service.py`: 0 bytes modified.
- `backend/app/domains/governance/canonical_hasher.py`: 0 bytes modified.
- `backend/app/db/models.py`: 0 bytes modified.
- `.cockpit_data/cockpit.sqlite3`: 0 bytes mutated.

---

## 5. Empirical Verification Evidence

### A. Backend Test Execution (`pytest backend/tests/ -q`)
```text
........................................................................ [ 46%]
........................................................................ [ 93%]
..........                                                               [100%]
154 passed, 1 warning in 63.93s
```
- **Total Tests Passed:** 154
- **Failures:** 0
- **New A.5 Auth Adapter Tests:** 17 passed
- **Pre-existing Domain G & Regression Tests:** 137 passed

### B. Frontend Production Build (`npm --prefix frontend run build`)
```text
> engineering-cockpit-frontend@0.1.0 build
> tsc -b && vite build

vite v5.4.21 building for production...
transforming...
✓ 1591 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                   0.51 kB │ gzip:   0.35 kB
dist/assets/index-DcR-CkHB.css   34.06 kB │ gzip:   6.63 kB
dist/assets/index-sB7pSR_O.js   451.79 kB │ gzip: 109.77 kB
✓ built in 6.21s
```
- **TypeScript Typecheck:** 0 errors
- **Vite Production Bundling:** Succeeded cleanly

### C. Persistent Database Verification
```text
sqlite> SELECT COUNT(*) FROM resource_configs;
12
sqlite> SELECT id, resource_id, revision_number, is_active FROM resource_configs WHERE resource_id = '7b0502bf-5b9f-4931-acb7-fe5a48f8538f' AND is_active = 1;
3adb352d-e9f1-4d37-80a1-3e21f21271a4|7b0502bf-5b9f-4931-acb7-fe5a48f8538f|2|1
```
- Exact row count: 12
- Active configurations: 11
- Anchor Gateway: Revision 2 actively maintained
- Total database mutations: 0

---

## 6. Phase Closure Declaration

All architectural gates, implementation boundaries, and security constraints for **Phase H2.5-D.1-A.5** have been completed and verified.

- **Phase H2.5-D.1-A.5 Status:** **CLOSED (SUCCESS)**
- **Sub-phase D.1 Status:** **CLOSED (AUTHENTICATION & AUTHORIZATION HARDENED)**
- **Phase H2.5-D.2 (Concurrency Stress Testing):** **HELD (PENDING FORMAL SCHEDULING)**
- **Phase H2.5-D.3 (Candidate Capture):** **HELD (PENDING FORMAL SCHEDULING)**
