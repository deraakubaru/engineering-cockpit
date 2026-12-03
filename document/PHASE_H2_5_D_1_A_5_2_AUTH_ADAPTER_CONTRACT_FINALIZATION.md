# Phase H2.5-D.1-A.5.2 — Authentication Adapter Contract Finalization & Implementation Boundary Lock Report
## Gate D.1-A.5.2: Finalized LOCAL Contract, Honest Credential Semantics, Complete Frontend/Backend Boundaries & Isolated Test Architecture

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.5.2  
**Mode:** STRICT READ-ONLY DESIGN RECONCILIATION  
**Predecessors:** H2.5-D.1-A.3, A.3.1, A.4, A.5, A.5.1  
**Architecture Authority:** Ratified Domain G Contracts, ADR-021, ADR-040, ADR-047, ADR-049, ADR-059, ADR-060  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Date:** 2026-11-18  

---

## 1. Executive Summary

Phase H2.5-D.1-A.5.2 delivers the **authoritative contract finalization and implementation boundary lock** for the Authentication Adapter. Building upon the reconciliations of Phase H2.5-D.1-A.5.1, this phase resolves all remaining contradictions, eliminates security ambiguities, and produces an execution-ready blueprint for Phase H2.5-D.1-A.5 implementation.

The critical corrections finalized in this phase:
1. **Honest Credential Expiry Semantics (Reconciliation A):** Formally selected **Model A (Persistent Workstation Credential)**. Resolved the previous contradiction by establishing that persistent workstation tokens do not possess an artificial rolling expiration (`expires_at = None`). Documented the true operational lifecycle and residual risks honestly.
2. **Complete Frontend Implementation Boundary (Reconciliation B):** Corrected the previous backend-only file boundary. Formally incorporated `frontend/src/lib/api.ts` (Authorization header injection and 401 interception) and `frontend/src/components/OperatorAuthModal.tsx` (token entry UI) into the authorized implementation scope, while accurately scoping `sessionStorage` limitations.
3. **Loopback Network Isolation & Fail-Closed Startup (Reconciliation C):** Gated LOCAL unauthenticated read access behind a mandatory startup assertion that binds Uvicorn strictly to loopback (`127.0.0.1`), failing closed if any public interface is configured. Explicitly documented the non-browser local process threat.
4. **SSE Ticket Reconnect Resolution (Reconciliation D):** Acknowledged the structural flaw of native `EventSource` auto-reconnect with single-use tickets. Confirmed native unauthenticated `EventSource` for LOCAL loopback, while formally deferring SERVER/CLOUD SSE to fetch-based streaming with bearer tokens.
5. **Exact Normalized Principal & A.3 Integration (Reconciliation E):** Codified the exact principal dictionary emitted into `scope["state"]["user"]`, clarified that LOCAL credentials authenticate the workstation environment rather than individual human identity, and attributed the role catalog to Domain G governance contracts rather than ADR-060.
6. **Implementable Token File Security (Reconciliation F):** Specified atomic write replacement (`os.replace`), POSIX `0o600` permissions, verifiable Windows user ACL enforcement, and fail-closed behavior on corrupted files (rejecting silent regeneration).
7. **Strict Governance & Test Database Isolation (Reconciliation H):** Redesigned the test strategy to mandate disposable in-memory/temporary SQLite databases for all mutative lifecycle tests, guaranteeing zero mutations to `.cockpit_data/cockpit.sqlite3`.

This phase was executed under **STRICT READ-ONLY** governance: zero application code was modified, zero dependencies were added, SQLite persistent data remains untouched, and multi-process concurrency (H2.5-D.2) and baseline candidate capture (H2.5-D.3) remain strictly **HELD**.

---

## 2. Git Scope & Non-Mutation Attestation

### 2.1 Working-Tree Integrity Baseline
- **Git HEAD at Initiation:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09` `[VERIFIED FACT]`
- **Application Source Files Modified:** Exactly **0 files** (0 lines of application code modified) `[VERIFIED FACT]`
- **Backend Virtual Environment (`.venv`):** **0 packages installed or updated** `[VERIFIED FACT]`
- **Database / SQLite State (`.cockpit_data/cockpit.sqlite3`):** **0 migrations, 0 rows modified** `[VERIFIED FACT]`
- **Managed Repositories (`C:\laragon\www\*`):** **0 file mutations** `[VERIFIED FACT]`
- **Pre-Existing Dirty State:** All working tree changes from prior phases (A.3, A.4, C, H1, H2.1–H2.4) were preserved intact without reset, stash, or clean `[VERIFIED FACT]`

### 2.2 Scope Attestation Table

| Component | Target Location | Permitted Action | Actual Action | Deviation |
| :--- | :--- | :---: | :---: | :---: |
| `backend/app/api/v1/router.py` | Application Router | READ-ONLY | Inspected (Lines 2915–3328) | None |
| `backend/app/core/config.py` | Configuration | READ-ONLY | Inspected (Lines 1–45) | None |
| `backend/app/main.py` | ASGI App Entry | READ-ONLY | Inspected | None |
| `frontend/src/lib/api.ts` | Frontend API Client | READ-ONLY | Inspected (Lines 1–44) | None |
| `frontend/src/App.tsx` | Frontend Root Component | READ-ONLY | Inspected (Lines 1–320) | None |
| `frontend/src/components/LiveLogViewer.tsx` | Log Viewer Component | READ-ONLY | Inspected (Lines 1–175) | None |
| `frontend/vite.config.ts` | Vite Build/Dev Config | READ-ONLY | Inspected (Lines 1–16) | None |
| `.cockpit_data/cockpit.sqlite3` | Persistent State | ZERO WRITES | Inspected (Read-only) | None |

---

## 3. Evidence References & Inspected Source Locations

Direct code inspection establishes the empirical foundation for this finalization:

1. **Frontend Request Flow (`frontend/src/lib/api.ts`):**
   - Line 1: `const API_BASE = 'http://127.0.0.1:8765/api/v1';` `[VERIFIED FACT]`
   - Bypasses Vite dev proxy (`port 5175` to `port 8765` directly via cross-origin fetch).
   - Zero authentication headers currently attached; no 401 interception logic exists.
2. **Streaming Endpoints (`frontend/src/App.tsx`, `frontend/src/components/LiveLogViewer.tsx`):**
   - `App.tsx:283`: `new EventSource('http://127.0.0.1:8765/api/v1/stream/events')` `[VERIFIED FACT]`
   - `LiveLogViewer.tsx:163`: `new EventSource('http://127.0.0.1:8765/api/v1/stream/logs?...')` `[VERIFIED FACT]`
   - Both utilize native browser `EventSource` with zero custom headers.
3. **Backend Configuration (`backend/app/core/config.py`):**
   - `CockpitSettings.host = "127.0.0.1"`, `port = 8765`, `deployment_profile = DeploymentProfile.LOCAL`.
   - `cors_origins = ["http://localhost:5175", "http://127.0.0.1:5175", "http://localhost:8765", "http://127.0.0.1:8765"]`.
4. **Backend Authorization Engine (`backend/app/api/v1/router.py`):**
   - Lines 2959–2984: `get_current_user` extracts `request.state.user`. Fails closed with 401 if `None`.
   - Lines 3020–3188: `require_permission` validates `is_operator`, checks role collision (`role_set == roles_set`), enforces `RESTRICTED_ROLES`, validates permissions against `role_envelope`.
   - Crucial Verification: `require_permission` **never checks or validates an `expires_at` field** `[VERIFIED FACT]`.

---

## 4. Architectural Decision Matrix across Reconciliations

| Reconciliation Area | Prior Status (A.5.1) | Contradiction / Weakness Identified | Finalized Resolution (A.5.2) | Classification |
| :--- | :--- | :--- | :--- | :---: |
| **A. Credential Expiry** | Rolling `now + 12h` on persistent token. | False claim of replay mitigation; token survived restart while claiming expiry. | **Model A Selected:** Persistent Workstation Token. `expires_at = None`. Documented honest lifecycle. | `RATIFIED CONTRACT` |
| **B. Frontend Boundary** | Backend-only files allowed. | Incomplete scope: promised token modal & headers but excluded frontend files. | **Explicit Frontend Scope:** Added `api.ts` and `OperatorAuthModal.tsx` to allowed files. Scoped `sessionStorage`. | `RATIFIED CONTRACT` |
| **C. Network & Read-Only** | Unauthenticated read access on loopback. | CORS mischaracterized as access control; no check preventing external binding. | **Fail-Closed Loopback Assertion:** Must bind strictly to `127.0.0.1`. Documented non-browser local process risk. | `RATIFIED CONTRACT` |
| **D. SSE Reconnect** | Ephemeral tickets for EventSource. | Native `EventSource` cannot exchange tickets on auto-reconnect. | **Bifurcated Streaming:** LOCAL unauthenticated loopback; SERVER/CLOUD deferred to fetch-based streaming. | `DESIGN RECOMMENDATION` |
| **E. Principal Contract** | Static dictionary claimed compatible. | Local token represents workstation, not human. ADR-060 misattributed for roles. | **Normalized Principal:** Verified against A.3 rules. Clarified workstation-identity scope and Domain G role authority. | `RATIFIED CONTRACT` |
| **F. Token File Security** | Silent regeneration on corruption. | Silent regen masks errors and breaks running sessions; Windows ACL vague. | **Fail-Closed on Corrupt:** Startup aborts on corrupt file. Concrete Windows ACL enforcement specified. | `RATIFIED CONTRACT` |
| **G. Enterprise Boundary** | High-level overview. | Replay protection and token types insufficiently bounded. | **Strictly Bounded:** Method/path binding for HMAC; Access Token mandate for OIDC. Implementation deferred. | `RATIFIED CONTRACT` |
| **H. Test Isolation** | Integration tests against active DB. | Risk of mutating persistent SQLite during candidate creation tests. | **Disposable DB Fixture Mandate:** All integration tests execute against in-memory or temporary SQLite. | `RATIFIED CONTRACT` |

---

## 5. Reconciliation A — Credential Expiry Semantics

### 5.1 Comparative Analysis: Model A vs. Model B

| Dimension | Model A: Persistent Workstation Credential | Model B: Short-Lived Session Exchange |
| :--- | :--- | :--- |
| **Mechanism** | The secret in `.cockpit_data/local_token` is transmitted directly via `Authorization: Bearer <local_token>`. | Local token is exchanged via `POST /auth/session` for an ephemeral in-memory session token (`cockpit_sess_...`). |
| **Longevity** | Valid until explicitly rotated (`cockpit auth rotate`) or revoked (`cockpit auth revoke`). Survives restarts. | Session token expires after fixed TTL (e.g. 8 hours). Wiped on backend restart. |
| **`expires_at` Semantics** | **`expires_at = None`**. No false claim of automatic expiration. | **`expires_at = timestamp`**. Cryptographically and server-side enforced in memory. |
| **Operational Complexity** | Low. Zero state, zero cleanup timers, zero session registries. | Medium. Requires in-memory session registry, expiration reaper, renewal endpoint. |
| **Local Developer Friction** | Low. Engineer enters token once per tab session; survives backend restarts during active development. | High. Sessions terminate on every backend reload or after 8 hours; engineer must re-enter token repeatedly. |
| **Security Reality on Workstation** | If attacker has local OS read access, they can steal `.cockpit_data/local_token`. | If attacker has local OS read access, they can steal `.cockpit_data/local_token` and mint their own session anytime. |
| **Verdict** | **SELECTED FOR LOCAL PROFILE** | **RESERVED FOR SERVER/CLOUD** |

### 5.2 Ratified Model A Contract Specifications `[RATIFIED CONTRACT]`
1. **Honest Lifetime Semantics:** 
   The token generated in `.cockpit_data/local_token` is a long-lived Workstation API Secret. It does not expire automatically.
2. **Principal Claim Representation:**
   In `TrustedPrincipal`, `authenticated_at = datetime.now(timezone.utc)` records when the request was authenticated. `expires_at = None` truthfully represents that the credential does not expire.
3. **Rotation & Revocation:**
   - **Rotation:** Triggered via CLI `cockpit auth rotate` or `--rotate-token` startup argument. The file is replaced atomically; all active browser tabs using the old token immediately fail with `HTTP 401 Unauthorized`.
   - **Revocation:** Triggered via CLI `cockpit auth revoke`. The file is unlinked; in-memory token is set to `None`; all subsequent mutations fail with `HTTP 401 Unauthorized`.
4. **Stolen-Token Threat Assessment:**
   Because the token is persistent, if extracted from disk or browser memory, it remains usable until rotated. This risk is accepted for the `LOCAL` workstation profile, exactly mirroring the security model of local Docker (`~/.docker/config.json`) and Kubernetes (`~/.kube/config`).

---

## 6. Reconciliation B — Complete Frontend Implementation Boundary

### 6.1 Authorized Frontend Implementation Files `[RATIFIED CONTRACT]`
To bridge the architectural gap where A.5.1 promised UI token entry without frontend files, the implementation boundary is formally expanded to include:

1. `frontend/src/lib/api.ts` (MODIFY):
   - Add Authorization header injection: if `sessionStorage.getItem('cockpit_operator_token')` is present, attach `Authorization: Bearer <token>`.
   - Add 401 response interception: on receiving `HTTP 401 Unauthorized`, dispatch custom window event `cockpit:auth_required` and throw typed `AuthenticationRequiredError`.
   - Prevent secret leakage: ensure token values are excluded from console error messages and telemetry.
2. `frontend/src/components/OperatorAuthModal.tsx` (NEW isolated component):
   - Lightweight modal dialog listening to `cockpit:auth_required` or opened via navigation header.
   - Text input for pasting the Local Operator Token.
   - Saves token to `sessionStorage.setItem('cockpit_operator_token', token.trim())`.
   - Provides clear instructions: *"Paste the operator token printed in your terminal or found in .cockpit_data/local_token"*.
   - Includes "Clear Token / Logout" button.
3. `frontend/src/App.tsx` (MODIFY - Minimal Integration):
   - Mount `<OperatorAuthModal />` and add an "Operator Status" badge to the top navigation header.

### 6.2 Realistic Assessment of `sessionStorage` `[RATIFIED CONTRACT]`
`sessionStorage` is selected for browser token persistence based on strict architectural realities:
- **What it does:** Scopes the token strictly to the current browser tab. The token is never written to the browser's persistent disk storage (`localStorage`) and is purged the instant the tab is closed.
- **What it DOES NOT do:** `sessionStorage` is **NOT a secure hardware vault**. It is accessible to any JavaScript running in the same origin (`http://localhost:5175`). It does not protect against same-origin Cross-Site Scripting (XSS).
- **Residual Risk Posture:** Mitigated by the absence of third-party scripts, zero CDN dependencies, and strict local origin bounding.

---

## 7. Reconciliation C — LOCAL Network and Read-Only Boundary

### 7.1 Fail-Closed Loopback Binding Assertion `[RATIFIED CONTRACT]`
To ensure that unauthenticated read-only endpoints are never exposed to external networks, the backend application must enforce a strict startup assertion in `backend/app/main.py`:

```python
# In backend/app/main.py (Startup Lifespan Assertion)
if settings.deployment_profile == DeploymentProfile.LOCAL:
    allowed_loopback_hosts = {"127.0.0.1", "localhost", "::1"}
    if settings.host not in allowed_loopback_hosts:
        logger.critical(
            f"SECURITY FATAL: DeploymentProfile.LOCAL must bind exclusively to loopback interfaces {allowed_loopback_hosts}. "
            f"Configured host '{settings.host}' exposes unauthenticated telemetry to the network. Aborting startup."
        )
        raise SystemExit(1)
```

### 7.2 Read-Only Access & Threat Realities `[RATIFIED CONTRACT]`
- **Protected Endpoints:**
  - `POST /workspaces/{id}/harness/baseline/validate`
  - `GET /workspaces/{id}/harness/baseline/active`
  - `GET /workspaces/{id}/harness/baseline/history`
  - `GET /api/v1/stream/events`
  - `GET /api/v1/stream/logs`
- **CORS vs. Network Access Reality:**
  CORS is a browser-enforced mechanism that prevents unauthorized origins from reading response bodies via JavaScript. It is **NOT** a firewall, network filter, or request authorization mechanism. Non-browser local processes (`curl`, scripts, local daemons) bypass CORS entirely.
- **Non-Browser Local Process Threat (Accepted Risk):**
  Any process executing on the workstation under any user account can connect to `127.0.0.1:8765` and read baseline telemetry. This is accepted as a **LOW residual risk** under the authority of Domain G governance: on a developer workstation, the engineer already possesses full read access to `.cockpit_data/cockpit.sqlite3` and the underlying git repositories.
- **SERVER/CLOUD Prohibition:**
  This unauthenticated read access policy **MUST NEVER** be inherited by `SERVER` or `CLOUD`. In networked profiles, all read endpoints mandate authenticated sessions with `baseline:read` permission.

---

## 8. Reconciliation D — SSE Ticket Reconnect Resolution

### 8.1 Structural Incompatibility of Native `EventSource` with Single-Use Tickets `[VERIFIED FACT]`
Native browser `EventSource` automatically attempts reconnection when an HTTP stream is interrupted. During automatic reconnection, the browser re-issues a GET request to the exact initial URL. If that URL contains a single-use ticket (`?ticket=<uuid>`), the server rejects the re-connection with `HTTP 401 Unauthorized` because the ticket was already consumed upon first connection.

### 8.2 Final Reconciled Streaming Architecture `[RATIFIED CONTRACT]`
1. **For `DeploymentProfile.LOCAL`:**
   - Continue utilizing **native browser `EventSource` without credentials**.
   - Because `/stream/events` and `/stream/logs` are unauthenticated on loopback, native browser auto-reconnect functions seamlessly without tokens, tickets, or query-string parameters.
2. **For `DeploymentProfile.SERVER` and `CLOUD` (Deferred Specification):**
   - **Native `EventSource` with single-use tickets is FORMALLY DEFERRED.**
   - Networked profiles must implement **Fetch-Based Streaming** utilizing the standard `fetch()` API with `ReadableStreamDefaultReader` and standard `Authorization: Bearer <token>` headers.
   - On connection drop, the fetch-based client catches the disconnect, requests a refreshed bearer token if necessary, and re-establishes the stream with an updated `Last-Event-ID` header.

---

## 9. Reconciliation E — Final LOCAL Principal Contract & A.3 Compatibility

### 9.1 Normalized `TrustedPrincipal` Schema `[RATIFIED CONTRACT]`

```python
{
    "sub": "local-workstation-operator",
    "username": "local_operator",
    "role": "operator",
    "roles": ["operator"],
    "permissions": [
        "baseline:candidate:create",
        "baseline:promote",
        "baseline:deactivate"
    ],
    "is_operator": True,
    "auth_method": "LOCAL_TOKEN",
    "issuer": "cockpit-local",
    "audience": "cockpit-api",
    "authenticated_at": "2026-11-18T13:00:00Z",
    "expires_at": None  # Model A: Persistent token has no artificial rolling expiration
}
```

### 9.2 Proven A.3 Authorization Engine Alignment `[VERIFIED FACT]`

| Validation Rule in `router.py` | Enforced Value in Adapter | Result |
| :--- | :--- | :---: |
| **Actor Resolution (`Line 3024`)** | `username = "local_operator"` | Resolves actor as `"local_operator"`. |
| **Revocation Check (`Line 3031`)** | `is_operator = True` | Passes (not `False`). |
| **Role Normalization (`Line 3038`)** | `role = "operator"`, `roles = ["operator"]` | Sets: `role_set = {"operator"}`, `roles_set = {"operator"}`. |
| **Collision Gate (`Line 3090`)** | `role_set == roles_set` | **PASS (Zero collision).** |
| **Catalog Membership (`Line 3144`)** | `"operator"` in `ROLE_PERMISSIONS_CATALOG` | **PASS.** |
| **Restricted Role Check (`Line 3152`)**| `"operator"` not in `{"viewer", "guest"}` | **PASS.** |
| **Envelope Containment (`Line 3167`)**| All permissions match `ROLE_PERMISSIONS_CATALOG["operator"]` | **PASS (Zero unauthorized expansions).** |
| **Positive Gate (`Line 3180`)** | Matches required permission | **PASS.** |

### 9.3 Crucial Identity & Architectural Attributions `[RATIFIED CONTRACT]`
1. **Workstation vs. Human Identity:** The LOCAL token authenticates the *workstation environment*, not an individual human. Audit logs attribute operations to the local workstation operator (`"local_operator"`).
2. **Governance Authority Clarification:** The baseline role permissions catalog (`operator`, `lead_engineer`, `promoter`, `deactivator`, `author`, `viewer`, `guest`) was defined and locked in **Domain G Harness Governance Specifications (Phase H2.5-D.1-A.3)**, not ADR-060. ADR-060 established the structural baseline lifecycle and hashing requirements.

---

## 10. Reconciliation F — Token File Security, Permissions & Recovery

### 10.1 Atomic Generation & Storage Sequence `[RATIFIED CONTRACT]`
1. Token generated via `secrets.token_urlsafe(32)` (prefixed with `cockpit_sec_`).
2. Written to `.cockpit_data/local_token.tmp`.
3. Flushed and synced: `f.flush()`; `os.fsync(f.fileno())`.
4. Permissions secured on `.cockpit_data/local_token.tmp` prior to replacement.
5. Atomic replacement: `os.replace(".cockpit_data/local_token.tmp", ".cockpit_data/local_token")`.

### 10.2 Verifiable Filesystem ACL Enforcement `[RATIFIED CONTRACT]`
- **POSIX (Linux / macOS):** `os.chmod(token_path, 0o600)` (read/write exclusively by file owner). Parent directory `.cockpit_data` set to `0o700`.
- **Windows (NTFS):**
  When running on Windows, standard `os.chmod` only toggles the read-only flag and does not restrict ACLs. Therefore, on Windows systems, the adapter enforces user ACLs via Windows `icacls.exe`:
  ```python
  # Windows ACL hardening via standard icacls utility
  subprocess.run(
      ["icacls", str(token_path), "/inheritance:r", "/grant:r", f"{os.getlogin()}:(R,W)"],
      capture_output=True,
      check=True
  )
  ```
  This removes inherited permissions from other users and grants read/write access solely to the currently logged-in Windows user account.

### 10.3 Corrupted File Handling: Fail-Closed Mandate `[RATIFIED CONTRACT]`
If `.cockpit_data/local_token` exists but is empty, unreadable, or contains invalid data:
- **The backend MUST NOT silently regenerate a new token.** Silent regeneration masks filesystem corruption, silently invalidates active operator sessions, and introduces race conditions.
- **The backend MUST fail closed on startup:**
  ```python
  raise RuntimeError(
      f"SECURITY FATAL: Local token file '{token_path}' is corrupted or unreadable. "
      f"Startup aborted. The operator must verify the file or explicitly execute 'python -m app.cli reset-token'."
  )
  ```

---

## 11. Reconciliation G — SERVER and CLOUD Bounded Contracts (Deferred)

Implementation is deferred to future enterprise phases; contracts are bounded herein:

### 11.1 `DeploymentProfile.SERVER` — Reverse-Proxy HMAC Contract `[RATIFIED CONTRACT]`
1. **Method & Path Signature Binding:** HMAC signs `f"{method}:{path}:{timestamp}:{nonce}:{identity_json}"`. This binds the signature to the specific HTTP operation, preventing signature copying from read to mutation endpoints.
2. **Replay Window:** Timestamp delta verified within $\le 60$ seconds. Nonces stored in a 60-second in-memory sliding cache.
3. **Proxy Header Sanitization:** Upstream reverse proxy must sanitize and strip incoming `X-Cockpit-*` headers from external clients before forwarding.
4. **Backend Network Isolation:** Cockpit in SERVER mode must never be directly accessible from untrusted networks.

### 11.2 `DeploymentProfile.CLOUD` — OIDC Bearer Token Contract `[RATIFIED CONTRACT]`
1. **Token Type Mandate:** Must be an OAuth2 **Access Token** (not an ID token) carrying `aud == cockpit-api`.
2. **Algorithm Restriction:** Only asymmetric `RS256` or `ES256` accepted; `none` and `HS256` strictly rejected.
3. **JWKS Cache & Outage:** Public keys cached with 24-hour TTL. Rate-limited on-demand refresh for unknown `kid` (max 1/60s). Fails closed with `HTTP 503` if IdP is unreachable and cache is empty.

---

## 12. Reconciliation H — Test Strategy with Database Isolation

### 12.1 Absolute Protection of Persistent SQLite `[RATIFIED CONTRACT]`
Integration tests for the Authentication Adapter must **NEVER execute against `.cockpit_data/cockpit.sqlite3`**.
- All tests creating baseline candidates, promoting, or deactivating must use a disposable SQLite test database (either in-memory `sqlite:///:memory:` or an isolated temporary file created via pytest `tmp_path`).
- Tests must instantiate clean database tables via `Base.metadata.create_all(engine)`.

### 12.2 Layer-Segregated Test Verification Matrix `[RATIFIED CONTRACT]`

```
===================================================================================================================
TEST LAYER                OBJECTIVE TESTED                             EXPECTED HTTP STATUS    DATABASE TARGET
===================================================================================================================
1. Authentication Layer   Missing Authorization Header                 HTTP 401 Unauthorized   None (Aborts in middleware)
                          Invalid / Forged Bearer Token                HTTP 401 Unauthorized   None (Aborts in middleware)
                          Valid Bearer Token                           Passes to Router        None (Middleware success)

2. Authorization Layer    Valid Token + Restricted Role (viewer)       HTTP 403 Forbidden      None (Aborts in require_permission)
                          Valid Token + Unknown Role                   HTTP 403 Forbidden      None (Aborts in require_permission)
                          Valid Token + Operator Role                  Passes to Endpoint      None (Authz success)

3. Business Validation    Valid Token + Non-existent Candidate ID      HTTP 404 Not Found      Isolated Test Database
                          Valid Token + Stale Evidence Digest          HTTP 422 Unprocessable  Isolated Test Database

4. Mutation Execution     Valid Token + Valid Candidate Creation       HTTP 200 OK (Created)   Isolated Test Database Only
===================================================================================================================
```

---

## 13. Corrected 15-Threat Security Model

In strict accordance with verification standards, proposed controls are **NOT marked as implemented or mitigated**. Only controls fully verified in prior completed gates (A.3, A.4) are marked as mitigated.

| Threat # | Threat Vector & Description | Current Implementation Status | Finalized Proposed Control | Residual Risk Posture | Required Verification Test | Required Future Gate |
| :-: | :--- | :---: | :--- | :---: | :--- | :---: |
| **1** | **Local token bootstrap compromise**<br>Token intercepted during initial generation. | `UNIMPLEMENTED` | Token logged only to local console stdout once; `0o600`/ACL; zero unauthenticated discovery endpoints. | Low (Attacker has shell access) | `test_no_unauthenticated_bootstrap_endpoint` | A.5 Implementation |
| **2** | **Token theft from frontend storage**<br>Script steals token from browser storage. | `UNIMPLEMENTED` | Stored exclusively in tab-scoped `sessionStorage`; cleared on tab close; never in `localStorage`. | Low (Requires same-origin XSS) | `test_frontend_storage_isolation` | A.5 Implementation |
| **3** | **Token file disclosure**<br>Unauthorized local process reads `.cockpit_data/local_token`. | `UNIMPLEMENTED` | File permissions restricted via `0o600` (POSIX) or `icacls` user grant (Windows). | Low (Root/Admin compromise) | `test_token_file_acl_permissions` | A.5 Implementation |
| **4** | **SSE authentication bypass**<br>Attacker accesses private event streams. | `UNIMPLEMENTED` | Loopback telemetry accepted in LOCAL; fetch-based streaming with bearer tokens for SERVER/CLOUD. | Low (Loopback gated) | `test_sse_loopback_isolation` | A.5 Implementation |
| **5** | **Unauthenticated read-only data disclosure**<br>Attacker queries baseline telemetry without login. | `UNIMPLEMENTED` (Open in LOCAL) | Documented operator risk acceptance for LOCAL loopback; mandatory `baseline:read` gate for SERVER/CLOUD. | Low (LOCAL) / None (SERVER/CLOUD) | `test_readonly_loopback_vs_networked` | A.5 Implementation |
| **6** | **Local process access**<br>Compromised workstation process hits port 8765. | `UNIMPLEMENTED` | Mutative baseline operations require valid Bearer token. Unauthenticated mutations fail with 401. | None for mutations | `test_local_process_mutation_without_token` | A.5 Implementation |
| **7** | **Credential replay**<br>Stolen persistent token replayed by unauthorized actor. | `UNIMPLEMENTED` | Persistent token Model A: explicit rotation (`cockpit auth rotate`) invalidates old tokens atomically. | Low (Operator can revoke) | `test_token_replay_after_rotation` | A.5 Implementation |
| **8** | **Token rotation race**<br>Active requests during token file replacement. | `UNIMPLEMENTED` | Atomic file replace via `os.replace`; in-memory token updated under thread lock. | None | `test_concurrent_rotation_during_request` | A.5 Implementation |
| **9** | **Corrupt or missing token file**<br>File truncated or unreadable on startup. | `UNIMPLEMENTED` | Fail-closed validation; auto-generation if missing; aborts startup if corrupt (no silent regen). | None | `test_corrupt_token_file_aborts_startup` | A.5 Implementation |
| **10** | **Proxy HMAC replay**<br>Signed reverse-proxy header replayed by attacker. | `UNIMPLEMENTED` | Method/path signature binding; timestamp delta $\le 60$s; 60-second sliding nonce cache. | None | `test_proxy_hmac_replay_prevention` | SERVER Gate |
| **11** | **Direct backend access**<br>Attacker connects directly to port 8765 bypassing proxy. | `UNIMPLEMENTED` | Mandatory HMAC signature verification; requests lacking valid proxy signature rejected with 401. | None | `test_direct_backend_access_rejected` | SERVER Gate |
| **12** | **OIDC signing-key rotation**<br>IdP rotates signing key; cache rejects valid JWT. | `UNIMPLEMENTED` | Rate-limited on-demand JWKS cache refresh upon encountering unknown `kid` (max 1 refresh/60s). | Low | `test_oidc_unknown_kid_cache_refresh` | CLOUD Gate |
| **13** | **Role mapping escalation**<br>Client asserts unauthorized role claims in request. | `MITIGATED (A.3)` | Roles mapped strictly server-side by adapter from configuration or verified IdP groups; client headers ignored. | None | Existing tests: `test_auth_5`, `test_auth_13` | A.3 (Closed) |
| **14** | **Middleware ordering fault**<br>Request reaches router before authentication adapter runs. | `UNIMPLEMENTED` | Strict ASGI stack declaration in `main.py`: `CORSMiddleware` $\to$ `LocalAuthMiddleware` $\to$ Router. | None | `test_middleware_execution_order` | A.5 Implementation |
| **15** | **Authentication outage**<br>Upstream IdP or disk failure stalls authentication pipeline. | `UNIMPLEMENTED` | Fail-closed with HTTP 503 for IdP network errors; cached JWKS used; clear diagnostic logs. | Low (Operational availability) | `test_auth_pipeline_outage_fail_closed` | CLOUD Gate |

---

## 14. Final Implementation Boundaries (Full Frontend + Backend Scope)

When Phase H2.5-D.1-A.5 implementation is authorized, changes must be **STRICTLY CONFINED** to the following files:

### 14.1 Allowed Files for Implementation `[RATIFIED CONTRACT]`
1. **Backend Configuration & Middleware:**
   - `backend/app/core/config.py` (Add `local_auth_token_path`, `local_operator_role`, `auth_adapter_type`).
   - `backend/app/core/auth_adapter.py` (NEW module: `LocalAuthMiddleware`, `LocalTokenManager`, `TrustedPrincipal`).
   - `backend/app/main.py` (Mount `LocalAuthMiddleware` after `CORSMiddleware`; add loopback startup assertion).
2. **Frontend Authentication Client & UI:**
   - `frontend/src/lib/api.ts` (Inject `Authorization: Bearer <token>` from `sessionStorage`; add 401 event dispatch).
   - `frontend/src/components/OperatorAuthModal.tsx` (NEW component: Token entry modal, storage in `sessionStorage`).
   - `frontend/src/App.tsx` (Mount modal component and operator status indicator).
3. **Targeted Test Module:**
   - `backend/tests/test_phase_h2_5_auth_adapter.py` (NEW test suite using disposable test databases).

### 14.2 Strictly Forbidden Files `[RATIFIED CONTRACT]`
- **`backend/app/api/v1/router.py`:** ZERO modifications. Locked under A.3.
- **`backend/app/domains/governance/baseline_service.py`:** ZERO modifications.
- **`backend/app/domains/governance/canonical_hasher.py`:** ZERO modifications.
- **`backend/app/db/models.py`:** ZERO modifications.
- **Persistent Database (`.cockpit_data/cockpit.sqlite3`):** ZERO writes or schema mutations.
- **Managed Repositories (`C:\laragon\www\*`):** ZERO modifications.

---

## 15. Final Gate Verdict

$$\mathbf{READY\_FOR\_IMPLEMENTATION\_SPECIFICATION}$$

### Verdict Rationale:
1. **Zero Working-Tree Mutation:** Application code, databases, and managed workspaces remain 100% untouched.
2. **Honest Credential Semantics Established:** Model A selected with explicit `expires_at = None`, eliminating false claims of rolling expiration.
3. **Complete Implementation Boundary:** Frontend API client, token entry modal, and backend middleware are fully bounded.
4. **Loopback Network Isolation Enforced:** LOCAL profile startup strictly fails closed if an external network bind is configured.
5. **SSE Reconnect Resolution Completed:** Native EventSource preserved for LOCAL loopback; fetch-based streaming designated for SERVER/CLOUD.
6. **Token File Security & Windows ACL Verifiable:** Implementable `icacls` controls and fail-closed corrupt file handling defined.
7. **Test Database Isolation Guaranteed:** All lifecycle integration tests mandated to run against disposable SQLite databases.

**Execution Gate Reminder:** Multi-process concurrency stress testing (H2.5-D.2) and baseline candidate capture (H2.5-D.3) remain strictly **HELD**.
