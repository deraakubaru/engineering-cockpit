# Phase H2.5-D.1-A.5.7.1 — Final Security Evidence Reconciliation & Complete D.1 Closure Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.5.7.1  
**Mode:** STRICT READ-ONLY SECURITY EVIDENCE RECONCILIATION  
**Predecessors:** H2.5-D.1-A.5.6, H2.5-D.1-A.5.7  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Target Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** Ratified Domain G Contracts, ADR-059, ADR-060  
**Final Gate Decision:** **`H2.5-D.1 FULLY CLOSED — READY FOR SEPARATE D.2 AUTHORIZATION`**

---

## 1. Executive Summary

This phase performs a focused, read-only reconciliation of the two remaining review observations from Phase H2.5-D.1-A.5.7:
1. **CORS Origin Allowlist Reconciliation (Port 5173 vs 5175):** Verified actual runtime frontend port versus backend configuration.
2. **Token Rotation Concurrency Semantics & Boundaries:** Formally documented the in-flight request lifecycle boundary without overstating immediate revocation capabilities.

With both items reconciled against concrete source evidence, Domain G Milestone D.1 is formally ratified as **FULLY CLOSED**.

---

## 2. Item 1: CORS Origin Allowlist Reconciliation (Port 5173 vs 5175)

### Review Observation
A.4 recorded the frontend running on port 5175, while the A.5.7 narrative mentioned ports 5173 and 5175. It required confirmation whether port 5173 was actually needed or if the allowlist contained unneeded ports.

### Source Inspection & Empirical Evidence
Direct inspection of the frontend and backend configurations reveals:

1. **Frontend Vite Configuration (`frontend/vite.config.ts`, lines 6–15):**
   ```typescript
   export default defineConfig({
     plugins: [react()],
     server: {
       port: 5175,
       proxy: {
         '/api': {
           target: 'http://127.0.0.1:8765',
           changeOrigin: true,
         },
       },
     },
   })
   ```
   The frontend dev server is explicitly pinned to port **5175**.

2. **Frontend Package Manifest (`frontend/package.json`, lines 7–10):**
   ```json
   "scripts": {
     "dev": "vite --port 5175",
     "build": "tsc -b && vite build",
     "preview": "vite preview --port 5175",
     "test": "vitest run"
   }
   ```
   Both the `dev` and `preview` scripts explicitly pass `--port 5175`.

3. **Backend CORS Settings (`backend/app/core/config.py`, lines 36–43):**
   ```python
   cors_origins: list[str] = Field(
       default_factory=lambda: [
           "http://localhost:5175",
           "http://127.0.0.1:5175",
           "http://localhost:8765",
           "http://127.0.0.1:8765",
       ]
   )
   ```
   `cors_origins` in `config.py` **already only contains port 5175** (plus self-origin 8765). Port 5173 is **not present** in `settings.cors_origins` at all!

4. **Integration Test Suite (`backend/tests/test_phase_h2_5_auth_adapter.py`, lines 361–366):**
   ```python
   resp = client.options(
       "/api/v1/workspaces",
       headers={
           "Origin": "http://localhost:5175",
           "Access-Control-Request-Method": "POST",
       },
   )
   assert resp.status_code == 200
   assert resp.headers.get("access-control-allow-origin") == "http://localhost:5175"
   ```

### Reconciliation Finding
Port 5173 is **not required, not configured, and not permitted** by `backend/app/core/config.py`. The mention of 5173 in the A.5.7 narrative was an inadvertent prose artifact citing standard Vite default conventions. The actual codebase is already tightly bound to `http://localhost:5175` and `http://127.0.0.1:5175`. No code modification is necessary.

---

## 3. Item 2: Token Rotation In-Flight Concurrency Semantics

### Review Observation
The implementation in `backend/app/core/auth_adapter.py` uses `stat() -> ACL check -> read_text()`. If token rotation occurs while a request is in progress, the exact semantics of "immediate revocation" must be accurately bounded.

### Formal Semantics & Architectural Boundary

```
[Incoming Request R1] ──► [HMAC Verification against T1] ──► [scope.state.user set] ──► [Handler Execution (In-Flight)]
                                                                                               │
[Operator CLI] ─────────► [rotate_token writes T2 on disk] ────────────────────────────────────┼───────── (R1 completes)
                                                                                               │
[Incoming Request R2] ──► [Cache Invalidation: T2 read]  ──► [HMAC against T1 fails (401)] ───┘
```

1. **New Incoming Requests (Post-Rotation):**
   - For all incoming requests arriving after `token_path` on disk has been replaced:
   - `LocalAuthMiddleware` invokes `self.token_manager.get_token()` under `threading.Lock()`.
   - `token_path.stat()` observes `st.st_mtime_ns != self._cached_mtime_ns` or `(st.st_dev, st.st_ino)` alteration.
   - The cache is wiped immediately, the new token `T2` is verified and cached, and the incoming token is evaluated against `T2`.
   - Any request presenting the rotated token `T1` is rejected immediately with HTTP 401.

2. **In-Flight Requests (Mid-Execution):**
   - If Request R1 completed its Bearer HMAC verification and set `scope.state.user` *before* the rotation write completed on disk, Request R1 is already executing downstream router dependencies and database operations.
   - Token rotation **does not preemptively abort, terminate, or rollback** in-flight ASGI handlers that were verified prior to rotation.
   - Request R1 executes to completion using the principal established at request ingress.

3. **Filesystem Read/Stat Race Window:**
   - Under `threading.Lock()`, Python thread access within the server process is strictly serialized.
   - If an external CLI rotation occurs precisely between `st = self.token_path.stat()` and `token = self.token_path.read_text()`:
     * `read_text()` obtains the new token `T2`.
     * Cached metadata temporarily retains `T1`'s stat values.
     * On the very next request, `stat()` observes the metadata discrepancy and updates the cache.
     * At no point can a request carry an expired token and be accepted once `T2` is loaded into memory.

4. **Single-Worker Invariant (ADR-060):**
   - Concurrency is strictly bounded by `SingleWorkerLock`: only one backend server process runs at any time, eliminating multi-node or multi-worker desynchronization risks.

**Conclusion:** The revocation claim is formally bounded: **Token rotation prevents any new request from authenticating with the previous token; requests already authenticated and in flight continue to completion.**

---

## 4. Final Security Control Scorecard

| Finding | Category | Status | Final Architecture Authority Reference |
|---|---|---|---|
| **SEC-H25-01** | Trusted ASGI Boundary | **CLOSED** | Pure ASGI middleware `LocalAuthMiddleware` enforces loopback & Bearer checks |
| **SEC-H25-02** | LOCAL CORS Boundary | **CLOSED** | Reconciled: strictly `localhost:5175`, `127.0.0.1:5175`, `8765`; zero wildcards |
| **SEC-H25-03** | Permission Escalation | **CLOSED** | Positive containment: explicit permissions cannot exceed cataloged role envelope |
| **SEC-H25-04** | Role/Roles Ambiguity | **CLOSED** | Conflicting `role` and `roles` claims strictly fail closed (HTTP 403) |
| **SEC-H25-05** | RBAC Provenance | **CLOSED** | Principal extracted strictly from `request.state.user`; client headers ignored |
| **SEC-H25-08** | Dynamic Principal | **CLOSED** | `is_operator = (role not in RESTRICTED_ROLES) and bool(perms)`; viewer/guest strictly unprivileged |
| **SEC-H25-09** | Snapshot Auth Bypass | **CLOSED** | Dual-layer enforcement: middleware regex + router `Depends(get_candidate_operator)`; actor provenance verified |
| **SEC-H25-10** | Token Rotation Cache | **CLOSED** | Synchronized metadata invalidation (`st_mtime_ns`, `size`, `inode`); in-flight boundary documented |
| **SEC-H25-11** | Host Boundary Model | **CLOSED** | Windows DACL protects against standard local users; system/admin root boundary accurately classified |
| **SEC-H25-12** | Credential Sanitization | **CLOSED** | `StrictSecretRedactionFilter` scrubs logs; memory-scrubbing accurately classified |

---

## 5. Working Tree & Persistent State Integrity

1. **Persistent SQLite (`.cockpit_data/cockpit.sqlite3`):**
   - Verified via read-only URI (`file:...mode=ro`).
   - `resource_configs` row count: **12**.
   - Anchor Gateway (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`): Revision 1 inactive (`is_active=0`), Revision 2 active (`is_active=1`).
   - Revisions >= 3 count: **0**.
   - Zero schema migrations, zero table alterations.
2. **Tracked Working Tree:**
   - All 11 pre-existing dirty files preserved.
3. **Forbidden Boundaries:**
   - `baseline_service.py`, `canonical_hasher.py`, `models.py`, and `C:\laragon\www\*` remained 100% untouched.

---

## 6. Final Gate Decision

# **`H2.5-D.1 FULLY CLOSED — READY FOR SEPARATE D.2 AUTHORIZATION`**

### Recommended Next Steps
1. **D.1 Milestone Status:** **COMPLETE & RATIFIED**. No further authentication or authorization audits required.
2. **Phase H2.5-D.2 (Multi-process concurrency stress testing):** Held awaiting separate, explicit user authorization.
3. **Phase H2.5-D.3 (Real candidate baseline capture):** Held awaiting completion and closure of Phase D.2.
