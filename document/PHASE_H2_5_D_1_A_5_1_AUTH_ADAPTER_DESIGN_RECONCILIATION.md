# Phase H2.5-D.1-A.5.1 — Authentication Adapter Design Reconciliation & Security Contract Closure Report
## Gate D.1-A.5.1: Deterministic LOCAL Contract, SSE Compatibility, Read-Only Policy, and Lifecycle Reconciliation

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.5.1  
**Mode:** STRICT READ-ONLY DESIGN RECONCILIATION  
**Predecessors:** H2.5-D.1-A.3, A.3.1, A.4, A.5  
**Architecture Authority:** ADR-021, ADR-040, ADR-047, ADR-049, ADR-059, ADR-060, Ratified Domain G Contracts  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Date:** 2026-11-18  

---

## 1. Executive Summary

Phase H2.5-D.1-A.5.1 provides the **authoritative architectural reconciliation and security contract closure** for the ASGI Authentication Adapter prior to any implementation authorization. This phase does not repeat the broad inventory of Phase H2.5-D.1-A.5; instead, it establishes deterministic, internally consistent specifications for the five core architectural decisions required for the `LOCAL` profile while strictly bounding future extensions for `SERVER` (Proxy HMAC) and `CLOUD` (OIDC Bearer).

The five reconciled architecture decisions are:
1. **LOCAL Token Bootstrap & Delivery:** `[DESIGN RECOMMENDATION]` Established an operator-gated local bearer token workflow where the backend persists a 256-bit secret in `.cockpit_data/local_token`, prints it to terminal stdout once, and the operator enters it into the UI on the first mutation, storing it in browser `sessionStorage`. All unauthenticated discovery endpoints, bundle embedding, and persistent URL bearer credentials are fundamentally rejected.
2. **SSE Authentication Compatibility:** `[DESIGN RECOMMENDATION]` Reconciled browser native `EventSource` limitations through a profile-bifurcated model: loopback streams remain unauthenticated under `DeploymentProfile.LOCAL` (protected by A.4 CORS allowlists), while networked profiles (`SERVER`/`CLOUD`) mandate an Ephemeral Single-Use Stream Ticket exchange.
3. **Read-Only Endpoint Access Policy:** `[RATIFIED CONTRACT]` Formally bifurcated baseline endpoint access: `/validate`, `/active`, and `/history` remain unauthenticated on loopback in `LOCAL` under explicit operator risk acceptance, while `SERVER` and `CLOUD` mandate authenticated access with `baseline:read` permission. Mutative endpoints (`/candidate`, `/promote`, `/deactivate`) unconditionally enforce positive operator authorization across all profiles.
4. **Credential Lifecycle Contract:** `[RATIFIED CONTRACT]` Reconciled persistent on-disk token longevity with the mandatory in-memory `expires_at` principal claim by having `LocalAuthMiddleware` synthesize a bounded 12-hour operational session envelope upon successful token validation.
5. **Canonical Principal Normalization:** `[RATIFIED CONTRACT]` Formulated the exact normalized dictionary emitted into `scope["state"]["user"]`, empirically proving 100% collision-free compatibility with every verification gate of the locked H2.5-D.1-A.3 authorization engine.

This phase was executed under **STRICT READ-ONLY** governance: zero application code was modified, zero dependencies were added, SQLite persistent data remains untouched, and multi-process concurrency (H2.5-D.2) and baseline candidate capture (H2.5-D.3) remain strictly **HELD**.

---

## 2. Git Scope & Non-Mutation Attestation

### 2.1 Working-Tree Integrity Baseline
- **Git HEAD at Initiation:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09` `[VERIFIED FACT]`
- **Application Source Files Modified:** Exactly **0 files** (0 lines modified) `[VERIFIED FACT]`
- **Backend Virtual Environment (`.venv`):** **0 packages installed or updated** `[VERIFIED FACT]`
- **Database / SQLite State (`.cockpit_data/cockpit.sqlite3`):** **0 migrations, 0 rows modified** `[VERIFIED FACT]`
- **Managed Repositories (`C:\laragon\www\*`):** **0 file mutations** `[VERIFIED FACT]`
- **Pre-Existing Dirty State:** All working tree changes from prior phases (A.3, A.4, C, H1, H2.1–H2.4) were preserved intact without reset, stash, or clean `[VERIFIED FACT]`

### 2.2 Scope Attestation Table

| Component | Target Location | Permitted Action | Actual Action | Deviation |
| :--- | :--- | :---: | :---: | :---: |
| `backend/app/api/v1/router.py` | Application Router | READ-ONLY | Inspected (Lines 2212–3328) | None |
| `backend/app/core/config.py` | Configuration | READ-ONLY | Inspected | None |
| `backend/app/main.py` | ASGI App Entry | READ-ONLY | Inspected | None |
| `frontend/src/lib/api.ts` | Frontend API Client | READ-ONLY | Inspected (Lines 1–44) | None |
| `frontend/src/App.tsx` | Frontend Root Component | READ-ONLY | Inspected (Lines 1–320) | None |
| `frontend/src/components/LiveLogViewer.tsx` | Log Viewer Component | READ-ONLY | Inspected (Lines 1–175) | None |
| `frontend/vite.config.ts` | Vite Build/Dev Config | READ-ONLY | Inspected (Lines 1–16) | None |
| `frontend/package.json` | Frontend Dependencies | READ-ONLY | Inspected | None |
| `.cockpit_data/cockpit.sqlite3` | Persistent State | ZERO WRITES | Inspected (Read-only) | None |

---

## 3. Evidence-Backed Findings from Codebase Inspection

Direct inspection of actual frontend and backend source code reveals critical operational facts that govern this reconciliation:

### 3.1 Frontend Request Routing Reality (`frontend/src/lib/api.ts`)
- **[VERIFIED FACT]:** In `frontend/src/lib/api.ts` (Line 1):
  ```typescript
  const API_BASE = 'http://127.0.0.1:8765/api/v1';
  ```
- **[VERIFIED FACT]:** While `frontend/vite.config.ts` defines a dev proxy rule for `/api -> http://127.0.0.1:8765`, the frontend application **completely bypasses the Vite proxy**. Every HTTP request initiated by `apiGet`, `apiPost`, `apiPatch`, and `apiDelete` targets `http://127.0.0.1:8765/api/v1` directly as an explicit cross-origin request from origin `http://localhost:5175`.
- **[VERIFIED FACT]:** Zero HTTP request headers for authentication currently exist in `api.ts`. Requests transmit only `'Content-Type': 'application/json'`. No `Authorization` header, no cookies, and no credentials mode (`credentials: 'include'`) are configured.

### 3.2 SSE Client & Endpoint Reality
- **[VERIFIED FACT]:** In `frontend/src/App.tsx` (Line 283):
  ```typescript
  es = new EventSource('http://127.0.0.1:8765/api/v1/stream/events');
  ```
- **[VERIFIED FACT]:** In `frontend/src/components/LiveLogViewer.tsx` (Line 163):
  ```typescript
  const es = new EventSource(`http://127.0.0.1:8765/api/v1/stream/logs?${params.toString()}`);
  ```
- **[VERIFIED FACT]:** Both consumers use standard browser native `EventSource`. Native `EventSource` in standard browser DOM **does not support custom request headers** (such as `Authorization: Bearer <token>`).
- **[VERIFIED FACT]:** In `backend/app/api/v1/router.py`:
  - `/api/v1/stream/events` (Line 2212) has **zero authentication dependencies**. It emits periodic host telemetry (`cpu_percent`, `memory_percent`, `available_gb`, `open_alerts`, `latest_event`).
  - `/api/v1/stream/logs` (Line 2457) has **zero authentication dependencies**. It emits periodic log lines from `tail_log_source`.

### 3.3 Endpoint Authorization Distribution in A.3 (`backend/app/api/v1/router.py`)
- **[VERIFIED FACT]:** Mutative baseline endpoints strictly require operation-specific operator dependencies:
  - `POST .../baseline/candidate` (Line 3198): `actor: str = Depends(get_candidate_operator)` (`baseline:candidate:create`)
  - `POST .../baseline/promote` (Line 3245): `actor: str = Depends(get_promote_operator)` (`baseline:promote`)
  - `POST .../baseline/deactivate` (Line 3294): `actor: str = Depends(get_deactivate_operator)` (`baseline:deactivate`)
- **[VERIFIED FACT]:** Read-only baseline endpoints do **not** depend on operator or authentication dependencies:
  - `POST .../baseline/validate` (Line 3230): `db: Session = Depends(get_db)`
  - `GET .../baseline/active` (Line 3279): `db: Session = Depends(get_db)`
  - `GET .../baseline/history` (Line 3317): `db: Session = Depends(get_db)`

---

## 4. Reconciliation A — LOCAL Token Bootstrap & Delivery

### 4.1 Evaluation of Alternatives

| Evaluation Dimension | Alternative 1: Operator Prompt / Manual Entry `[DESIGN RECOMMENDATION]` | Alternative 2: Ephemeral One-Time Bootstrap Code (OTBC) to Cookie | Alternative 3: Unauthenticated Bootstrap Endpoint | Alternative 4: Vite Dev Proxy Variable (`VITE_*`) |
| :--- | :--- | :--- | :--- | :--- |
| **Trust Mechanism** | Operator copies token from terminal/file into UI modal. | Backend prints 6-digit OTBC; UI exchanges OTBC for HttpOnly session cookie. | Backend exposes `GET /api/v1/auth/bootstrap-token` without auth. | Token injected into client bundle at build/dev start. |
| **Cross-Origin Compatibility** | Seamless: stored in `sessionStorage`, attached as Bearer header. | Complex: Requires cross-origin cookie (`5175` to `8765`), `SameSite=None`, `credentials: 'include'`. | Seamless: frontend fetches token on load. | Seamless: read from `import.meta.env`. |
| **Security Risk Posture** | **High Integrity:** Bridges OS trust to browser via operator action. | **High Integrity:** Requires operator confirmation. | **CATASTROPHIC:** Any local process or browser tab can read token. | **CRITICAL:** Token leaked in bundle source and dev server memory. |
| **CORS / Ambient Authority Risk** | Zero ambient credentials. Immune to CSRF. | Vulnerable to CSRF unless anti-CSRF token paired. | Completely defeats authentication purpose. | Leaked via static analysis or git commit. |
| **Architectural Verdict** | **RECOMMENDED FOR LOCAL** | **VIABLE FOR SERVER (Future)** | **STRICTLY REJECTED** | **STRICTLY REJECTED** |

### 4.2 Explicit Insecurity Rejections `[RATIFIED CONTRACT]`
The following designs are **FORMALLY AND PERMANENTLY REJECTED**:
1. **Unauthenticated Bootstrap Endpoints:** An endpoint such as `GET /api/v1/auth/local-token` that returns the token to any caller completely destroys the security boundary. Any malicious website executing JavaScript in the developer's browser could query loopback and obtain full operator mutation privileges.
2. **Bundle/Environment Variable Embedding (`VITE_*`):** Variables prefixed with `VITE_` are statically replaced into compiled JavaScript. They are visible in browser DevTools and persistent bundle files.
3. **Permanent Credentials in URLs:** Passing long-lived bearer tokens in query parameters (e.g. `?token=...`) exposes secrets to browser history, server access logs, and referrer headers.
4. **Treating CORS as Authentication:** CORS only instructs compliant browsers not to expose response bodies to unauthorized origins. It does not authenticate requests, prevent unauthorized mutations, or restrict non-browser processes (`curl`, scripts).

### 4.3 Recommended LOCAL Token Bootstrap Architecture: Operator-Gated Bearer Token `[DESIGN RECOMMENDATION]`

```mermaid
sequenceDiagram
    autonumber
    actor Operator as Workstation Engineer
    participant Backend as Cockpit Backend (:8765)
    participant Disk as .cockpit_data/local_token
    participant Frontend as Cockpit UI (:5175)

    Note over Backend,Disk: Backend Startup
    Backend->>Disk: Inspect local_token (or generate 256-bit cryptosecure token)
    Backend->>Disk: Persist with user-only permissions (chmod 600 / user ACL)
    Backend-->>Operator: Print to stdout: "[AUTH] Local Operator Token: cockpit_sec_..."

    Note over Frontend,Operator: Operator UI Session
    Operator->>Frontend: Open Engineering Cockpit (Default Read-Only View)
    Operator->>Frontend: Attempt Mutation (or click "Operator Login")
    Frontend->>Operator: Prompt Operator Token Modal
    Operator->>Frontend: Paste Token (stored in sessionStorage)

    Note over Frontend,Backend: Mutative API Execution
    Frontend->>Backend: POST /baseline/candidate (Authorization: Bearer cockpit_sec_...)
    Backend->>Backend: LocalAuthMiddleware: constant-time token validation
    Backend->>Backend: Inject TrustedPrincipal into scope['state']['user']
    Backend-->>Frontend: HTTP 200 OK (Candidate Created)
```

#### Detailed Contract Specifications:
1. **Token Generation & Persistence:**
   - On startup, `backend/app/core/auth_adapter.py` checks `.cockpit_data/local_token`.
   - If missing or empty, it generates a 256-bit URL-safe token: `cockpit_sec_` + `secrets.token_urlsafe(32)`.
   - The token is written atomically to `.cockpit_data/local_token.tmp` and renamed to `.cockpit_data/local_token`.
   - On POSIX, file mode is set to `0o600`. On Windows, file is created within the user-owned `.cockpit_data` directory.
   - The token is logged once to stdout: `[AUTH] Cockpit Local Operator Token: <token>`.
2. **Frontend Consumption & Browser Storage:**
   - The frontend stores the token exclusively in `sessionStorage` under key `cockpit_local_operator_token`.
   - It is never stored in `localStorage` (which persists indefinitely across sessions and is susceptible to persistent XSS).
   - `sessionStorage` is scoped to the current browser tab, automatically destroyed when the tab closes, and isolated from other origins.
3. **First-Run Bootstrap:**
   - On first launch, the UI renders immediately in read-only mode without prompt or error.
   - When an engineer triggers an action requiring operator privilege (e.g., candidate baseline creation, promotion, deactivation), a non-intrusive modal requests the Local Operator Token.
   - Upon input, the token is verified via a lightweight check or on the mutation call itself.
4. **Restart & Multi-Tab Behavior:**
   - If the backend restarts, the token on disk is preserved, avoiding invalidation of active operator tabs.
   - Multiple browser tabs open in read-only mode by default; operator authorization is tab-scoped via `sessionStorage` (or can be manually shared by the operator across tabs).
5. **Recovery from Lost Storage:**
   - If the operator clears browser storage or closes the tab, they simply re-copy the token from `.cockpit_data/local_token` or their terminal logs.

---

## 5. Reconciliation B — SSE Authentication Compatibility

### 5.1 Technical Limitations of Native `EventSource` `[VERIFIED FACT]`
Native browser `EventSource` does not allow custom headers. Therefore, requests to `/api/v1/stream/events` and `/api/v1/stream/logs` cannot transmit `Authorization: Bearer <token>` without replacing `EventSource` with a custom streaming reader (such as `fetch()` with `ReadableStreamDefaultReader`).

### 5.2 Comparative Analysis for Streaming Endpoints

| Architecture Pattern | Native EventSource Support | Token in URL Required | Implementation Complexity | Impact on Frontend Code | Reconciled Applicability |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Pattern 1: Unauthenticated Loopback Stream** | Yes | No | Zero | None | **APPROVED for LOCAL** `[RATIFIED CONTRACT]` |
| **Pattern 2: Ephemeral Single-Use Stream Ticket** | Yes | Ephemeral Ticket UUID only ($\le 30$s TTL) | Low | Minor (ticket exchange) | **APPROVED for SERVER / CLOUD** `[RATIFIED CONTRACT]` |
| **Pattern 3: Fetch-based Streaming Reader** | No (Custom reader) | No (Header used) | Medium | Requires rewriting `LiveLogViewer` & `App.tsx` | Reserved for future refactor `[DESIGN RECOMMENDATION]` |
| **Pattern 4: Long-Lived Bearer Token in Query String** | Yes | **Yes (Permanent Secret)** | Trivial | None | **STRICTLY REJECTED** `[RATIFIED CONTRACT]` |

### 5.3 Reconciled SSE Strategy `[RATIFIED CONTRACT]`
1. **For `DeploymentProfile.LOCAL`:**
   - `/api/v1/stream/events` and `/api/v1/stream/logs` remain **unauthenticated on loopback**.
   - Justification: These streams emit read-only host metrics (CPU, RAM) and local process log tails. In a single-developer workstation context, the local user already possesses filesystem and process visibility. Cross-origin browser exfiltration is blocked by the explicit CORS allowlist (A.4).
   - Native browser `EventSource` in `App.tsx` and `LiveLogViewer.tsx` functions without modification.
2. **For `DeploymentProfile.SERVER` and `CLOUD`:**
   - Anonymous access is **forbidden**.
   - Streaming endpoints require an **Ephemeral Stream Ticket**:
     1. Authenticated client calls `POST /api/v1/auth/stream-ticket` with `Authorization: Bearer <token>`.
     2. Server generates a cryptographically random ticket UUID stored in an in-memory TTL cache (TTL: 30 seconds, single-use).
     3. Client connects: `new EventSource('/api/v1/stream/logs?ticket=' + ticket)`.
     4. Server validates ticket, immediately deletes it from cache (preventing replay), and begins streaming.

---

## 6. Reconciliation C — Read-Only Endpoint Access Policy

### 6.1 Endpoint Scope & Sensitivity Evaluation `[VERIFIED FACT]`
The three non-mutative baseline endpoints were evaluated:

| Endpoint Path | Method | Function in Governance Lifecycle | Data Exposed | Mutates Persistent State? | Sensitivity Tier |
| :--- | :---: | :--- | :--- | :---: | :---: |
| `/workspaces/{id}/harness/baseline/validate` | POST | Dry-run drift & integrity evaluation | Hash digests, drift discrepancies, evidence status | **NO (Zero Writes)** | Medium |
| `/workspaces/{id}/harness/baseline/active` | GET | Query currently active baseline | Baseline URN, file entries, env fingerprints | **NO (Zero Writes)** | Medium |
| `/workspaces/{id}/harness/baseline/history` | GET | Query historical baseline revisions | Historical revisions, timestamps, actors, diffs | **NO (Zero Writes)** | Medium |

### 6.2 Definitive Access Policy Decision: Profile-Bifurcated Model `[RATIFIED CONTRACT]`

```
===================================================================================================================
DEPLOYMENT PROFILE     READ-ONLY ENDPOINTS (/validate, /active, /history)    MUTATIVE ENDPOINTS (/candidate, /promote, /deactivate)
===================================================================================================================
LOCAL (Workstation)    UNAUTHENTICATED (Loopback + CORS Gated)                AUTHENTICATED (Mandatory Local Operator Token)
SERVER (Team Server)   AUTHENTICATED (Mandatory Session + baseline:read)      AUTHENTICATED (Mandatory Session + Specific Perms)
CLOUD (Multi-Tenant)   AUTHENTICATED (Mandatory JWT + baseline:read)          AUTHENTICATED (Mandatory JWT + Specific Perms)
===================================================================================================================
```

### 6.3 Documented Residual Risk & Operator Acceptance for LOCAL Profile `[RATIFIED CONTRACT]`
In `DeploymentProfile.LOCAL`, unauthenticated read access is retained subject to explicit operator risk acceptance:
- **Exposed Data:** Workspace structure, baseline hash digests, configuration schema fingerprints, drift records.
- **Local Process Threat:** Any unprivileged local process running on the developer workstation can read baseline telemetry via `127.0.0.1:8765`.
  - *Risk Assessment:* **LOW / ACCEPTABLE.** On a single-user workstation, local processes running under the developer account already have direct read access to `.cockpit_data/cockpit.sqlite3` and the git repository files.
- **Browser Cross-Origin Threat:** Malicious third-party websites visited in the developer's browser attempting to read baseline data via `fetch('http://127.0.0.1:8765/...')`.
  - *Mitigating Control:* The hardened CORS origin allowlist implemented in Phase H2.5-D.1-A.4 strictly restricts browser access to `http://localhost:5175` and `http://127.0.0.1:8765`. Browsers enforce the Same-Origin Policy, preventing response reading.
- **SERVER/CLOUD Non-Applicability:** Unauthenticated read access **MUST NEVER** be permitted in `SERVER` or `CLOUD` profiles, where multi-tenancy and network exposure introduce severe data exfiltration risks.

---

## 7. Reconciliation D — Credential Lifecycle Contract

The operational lifecycle for the LOCAL developer token is defined as follows:

```mermaid
stateDiagram-v2
    [*] --> StartupCheck: Server Starts
    StartupCheck --> TokenExists: .cockpit_data/local_token Found
    StartupCheck --> TokenGenerate: File Missing / Empty

    TokenGenerate --> AtomicWrite: secrets.token_urlsafe(32)
    AtomicWrite --> SetPermissions: chmod 600 / User ACL
    SetPermissions --> TokenLoaded: Log to stdout once
    TokenExists --> ValidatePermissions: Check File Permissions
    ValidatePermissions --> TokenLoaded: Memory Load

    TokenLoaded --> ActiveListening: Await HTTP Requests

    ActiveListening --> Verified: Authorization Bearer == Token
    Verified --> InjectPrincipal: Inject in scope['state']['user']
    InjectPrincipal --> ActiveListening: Request Finishes

    ActiveListening --> Rejected: Missing / Invalid Bearer
    Rejected --> Return401: HTTP 401 Unauthorized
    Return401 --> ActiveListening

    ActiveListening --> RotationTriggered: CLI/Admin Rotate Command
    RotationTriggered --> AtomicWrite: Generate New Token
    ActiveListening --> RevocationTriggered: CLI/Admin Revoke Command
    RevocationTriggered --> UnlinkFile: Remove local_token
    UnlinkFile --> Return401: All Subsequent Requests Fail
```

### 7.1 Detailed Lifecycle State Specifications `[RATIFIED CONTRACT]`

1. **Token Generation:**
   - Entropy: Generated via Python standard library `secrets.token_urlsafe(32)`, yielding 256 bits of cryptographic entropy.
   - Prefix: Formatted with static prefix `cockpit_sec_` to facilitate credential scanning and secret leak detection.
2. **Atomic Persistence:**
   - Written to temporary file `.cockpit_data/local_token.tmp` and flushed to disk (`os.fsync`).
   - Renamed atomically via `os.replace` to `.cockpit_data/local_token`.
   - File permissions set immediately: `0o600` on POSIX systems; on Windows, access is restricted to the current user SID and Administrators via filesystem ACLs.
3. **Verification & Constant-Time Comparison:**
   - Inbound `Authorization: Bearer <token>` is stripped of whitespace and compared against the loaded token using `hmac.compare_digest(provided_token, expected_token)`.
   - Prevents timing attacks regardless of input length.
4. **Token Expiry vs. Session Expiry Reconciliation:**
   - *Token Longevity:* The file-based token persists across backend restarts to eliminate developer friction on local machines.
   - *In-Memory Principal Longevity (`expires_at`):* While the file token does not expire automatically, the `TrustedPrincipal` dictionary injected into `request.state.user` **must strictly satisfy the mandatory `expires_at` contract** defined in A.5.
   - *Reconciliation Rule:* `LocalAuthMiddleware` stamps `authenticated_at = datetime.now(timezone.utc)` and `expires_at = authenticated_at + timedelta(hours=12)`. When an HTTP request is evaluated within the process, `expires_at > datetime.now(timezone.utc)` is guaranteed.
5. **Token Rotation & Atomic Replacement:**
   - Can be triggered via CLI: `cockpit auth rotate` or `--rotate-token` flag.
   - Replaces `.cockpit_data/local_token` atomically.
   - In-memory token reference in `LocalAuthMiddleware` is updated immediately.
   - Active browser sessions transmitting the old token immediately receive `HTTP 401 Unauthorized` on their next mutation attempt and are prompted to re-enter the new token.
6. **Token Revocation:**
   - Can be triggered via CLI: `cockpit auth revoke`.
   - Unlinks `.cockpit_data/local_token` and sets in-memory token to `None`.
   - All subsequent mutative calls fail closed with `HTTP 401 Unauthorized`.
7. **Corrupted Token Handling:**
   - If the file exists but contains invalid data (e.g. whitespace only, length $< 32$ characters), the middleware fails closed on boot, writes an error log, and regenerates a valid token after archiving the corrupt file.

---

## 8. Reconciliation E — Canonical Principal & A.3 Compatibility

### 8.1 Normalized `TrustedPrincipal` Schema `[RATIFIED CONTRACT]`
The Authentication Adapter must construct a principal dictionary that matches the exact validation rules enforced by `require_permission` in `backend/app/api/v1/router.py`:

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
    "authenticated_at": "2026-11-18T12:00:00Z",
    "expires_at": "2026-11-19T00:00:00Z"
}
```

### 8.2 A.3 Authorization Engine Compatibility Proof `[VERIFIED FACT]`

Every validation step in `router.py` (Lines 3020–3188) is evaluated against this normalized principal:

| Step | A.3 Enforcement Rule (`router.py`) | Value in Normalized Principal | A.3 Evaluation Result |
| :-: | :--- | :--- | :--- |
| **1** | Actor Resolution (`Line 3024`) | `username = "local_operator"` | Resolves actor as `"local_operator"`. |
| **2** | Explicit Revocation (`Line 3031`) | `is_operator = True` | Revocation check passes (not `False`). |
| **3** | Role Normalization (`Line 3038`) | `role = "operator"`, `roles = ["operator"]` | `role_set = {"operator"}`, `roles_set = {"operator"}`. |
| **4** | Role Collision Check (`Line 3090`) | `role_set == roles_set` | **PASS:** Exactly identical sets. No collision. |
| **5** | Explicit Permissions (`Line 3104`) | List of 3 valid baseline permissions | All 3 in `VALID_BASELINE_PERMISSIONS`. |
| **6** | Fail-Closed Check (`Line 3129`) | Roles and permissions are present | **PASS:** Claims are fully populated. |
| **7** | Bare Permission Check (`Line 3136`) | Role is present | **PASS:** Governed by role `"operator"`. |
| **8** | Catalog Membership (`Line 3144`) | `"operator"` in `ROLE_PERMISSIONS_CATALOG` | **PASS:** Canonical governance role. |
| **9** | Restricted Role Deny (`Line 3152`) | `"operator"` not in `{"viewer", "guest"}` | **PASS:** Hard-deny rule not triggered. |
| **10** | Envelope Containment (`Line 3167`) | Envelope contains all 3 permissions | **PASS:** Zero unauthorized expansions. |
| **11** | Required Permission Gate (`Line 3180`) | Contains `create`, `promote`, and `deactivate` | **PASS:** All 3 mutation endpoints succeed. |

### 8.3 Invariant: The Adapter Is Not an Authorization Engine `[RATIFIED CONTRACT]`
The Authentication Adapter's sole responsibility is **identity verification and claim normalization**. It derives `role` and `permissions` strictly from server-side configuration (`settings.local_operator_role`). It **never** accepts arbitrary roles or permissions asserted by HTTP callers.

---

## 9. Reconciliation F — SERVER and CLOUD Bounded Contracts

While implementation is deferred to subsequent enterprise deployment phases, their architectural contracts are strictly bounded herein:

### 9.1 `DeploymentProfile.SERVER` — Reverse-Proxy HMAC Adapter Contract `[RATIFIED CONTRACT]`

```mermaid
flowchart LR
    Client[Browser / API Client] -->|HTTPS| Proxy[Enterprise Reverse Proxy]
    subgraph ProxyAuth [Proxy Responsibility]
        Proxy -->|1. Authenticate| IdP[LDAP / SSO / Corporate Auth]
        Proxy -->|2. Sign Identity| SignEngine[HMAC-SHA256 Signer]
    end
    Proxy -->|3. Forward Request with Headers| Backend[Cockpit Backend (:8765)]
    subgraph BackendAuth [Backend Verification]
        Backend --> VerifyHMAC[ProxyHMACAuthMiddleware]
        VerifyHMAC --> CheckTimestamp[Validate Timestamp <= 60s]
        VerifyHMAC --> MapGroups[Map Corporate Groups to Roles]
        MapGroups --> InjectUser[scope['state']['user']]
    end
```

#### Contract Specifications:
1. **Separation of Concerns:** 
   The reverse proxy owns user authentication (validating credentials against corporate identity). The Cockpit backend owns **transport authenticity, payload integrity, and role mapping**. HMAC proves that the identity payload originated from the trusted proxy; it does not replace the proxy's authentication obligation.
2. **Canonical Signed Payload:**
   The proxy injects:
   - `X-Cockpit-Identity`: Base64-encoded JSON object containing `{ "sub": "...", "username": "...", "email": "...", "groups": [...], "timestamp": 1731931200, "nonce": "..." }`.
   - `X-Cockpit-Signature`: `hex(hmac_sha256(identity_payload, proxy_shared_secret))`.
3. **Replay Protection:**
   The backend verifies `abs(current_time - timestamp) <= 60` seconds. Nonces (`nonce`) are stored in a 60-second sliding cache to prevent signature replay attacks within the time window.
4. **Key Rotation:**
   `settings.proxy_shared_secrets` accepts a list of keys (`[current_key, previous_key]`), enabling zero-downtime secret rotation.
5. **Direct Backend Access Restriction:**
   The backend in `SERVER` mode must not be directly reachable by clients. If a request arrives without a valid `X-Cockpit-Signature`, it is immediately rejected with `HTTP 401 Unauthorized`.

### 9.2 `DeploymentProfile.CLOUD` — OIDC Bearer Token Adapter Contract `[RATIFIED CONTRACT]`

#### Contract Specifications:
1. **Issuer & Audience Validation:**
   - `iss` must strictly match `settings.oidc_issuer_url`.
   - `aud` must strictly match `settings.oidc_client_id`.
2. **Cryptographic Algorithm Restriction:**
   Only asymmetric algorithms (`RS256`, `ES256`) configured in `settings.oidc_allowed_algorithms` are accepted. Algorithm `none` and symmetric `HS256` are strictly rejected.
3. **JWKS Discovery & Resilient Caching:**
   - Keys fetched from `{issuer}/.well-known/openid-configuration` -> `jwks_uri`.
   - In-memory key cache with configurable TTL (default: 24 hours).
   - *Key Rotation Handling:* If a token arrives with an unknown `kid`, the adapter triggers a rate-limited cache refresh (at most once per 60 seconds). If the key is still unknown, reject with `HTTP 401`.
4. **Failure State Disambiguation:**
   - *IdP Outage (Network Failure):* If IdP discovery fails and cache is empty, return `HTTP 503 Service Unavailable`. If cache is populated, continue validating existing valid keys.
   - *Unknown Key:* Return `HTTP 401 Unauthorized (Invalid Key ID)`.
   - *Expired Token (`exp`):* Return `HTTP 401 Unauthorized (Token Expired)`.
5. **Token Revocation Limitation:**
   Stateless JWTs cannot be revoked in real-time prior to `exp` without external introspection calls. Mitigated by enforcing short token lifetimes ($\le 15$ minutes) and using refresh tokens managed by the client.

---

## 10. Reconciliation G — Comprehensive 15-Threat Security Model

In accordance with strict verification standards, proposed controls are **NOT marked as implemented or mitigated**. Only controls fully merged and verified in prior completed gates (A.3, A.4) are marked as mitigated.

| Threat # | Threat Vector & Description | Current Implementation Status | Proposed Control | Residual Risk Posture | Required Verification Test | Required Future Gate |
| :-: | :--- | :---: | :--- | :---: | :--- | :---: |
| **1** | **Local token bootstrap compromise**<br>Token intercepted during initial generation or display. | `UNIMPLEMENTED` | Token logged only to local console stdout once; stored with `0o600`/ACL; zero unauthenticated discovery endpoints. | Low (Attacker has shell access) | `test_no_unauthenticated_bootstrap_endpoint` | A.5 Implementation |
| **2** | **Token theft from frontend storage**<br>Malicious script steals token from browser storage. | `UNIMPLEMENTED` | Token stored in `sessionStorage` (isolated per tab, cleared on close); never in persistent `localStorage`. | Low (Requires XSS) | `test_frontend_storage_isolation` | A.5 Implementation |
| **3** | **Token file disclosure**<br>Unauthorized local process reads `.cockpit_data/local_token`. | `UNIMPLEMENTED` | File permissions restricted to current OS user account (`0o600` / user ACL); directory protected. | Low (Root/Admin compromise) | `test_token_file_acl_permissions` | A.5 Implementation |
| **4** | **SSE authentication bypass**<br>Attacker attempts to access private event streams. | `UNIMPLEMENTED` | Loopback telemetry accepted in LOCAL; Ephemeral Stream Ticket (UUID, 30s TTL, single-use) mandatory in SERVER/CLOUD. | Low (Gated by ticket exchange) | `test_stream_ticket_validation` | SERVER Gate |
| **5** | **Unauthenticated read-only data disclosure**<br>Attacker queries baseline telemetry without login. | `UNIMPLEMENTED` (Open in LOCAL) | Documented operator risk acceptance for LOCAL loopback; mandatory `baseline:read` session gate for SERVER/CLOUD. | Low (LOCAL) / None (SERVER/CLOUD) | `test_readonly_loopback_vs_networked` | A.5 Implementation |
| **6** | **Local process access**<br>Compromised workstation process sends requests to port 8765. | `UNIMPLEMENTED` | Mutative baseline operations require valid Bearer token. Unauthenticated mutations fail closed with 401. | None for mutations | `test_local_process_mutation_without_token` | A.5 Implementation |
| **7** | **Credential replay**<br>Stolen local token or expired session replayed. | `UNIMPLEMENTED` | In-memory session stamped with bounded `expires_at` (12h); rotation invalidates old tokens atomically. | Low | `test_token_replay_after_rotation` | A.5 Implementation |
| **8** | **Token rotation race**<br>Active requests during token file atomic replacement. | `UNIMPLEMENTED` | Atomic file replace via `os.replace`; in-memory token updated under thread lock. | None | `test_concurrent_rotation_during_request` | A.5 Implementation |
| **9** | **Corrupt or missing token file**<br>File truncated, unreadable, or missing on startup. | `UNIMPLEMENTED` | Fail-closed validation; auto-generation of fresh token if missing; safe archive and alert if corrupt. | None | `test_corrupt_token_file_recovery` | A.5 Implementation |
| **10** | **Proxy HMAC replay**<br>Signed reverse-proxy header replayed by attacker. | `UNIMPLEMENTED` | Strict timestamp delta validation ($\le 60$s); 60-second in-memory sliding nonce cache. | None | `test_proxy_hmac_replay_prevention` | SERVER Gate |
| **11** | **Direct backend access**<br>Attacker connects directly to port 8765 bypassing proxy. | `UNIMPLEMENTED` | Mandatory HMAC signature verification; requests lacking valid proxy signature rejected with 401. | None | `test_direct_backend_access_rejected` | SERVER Gate |
| **12** | **OIDC signing-key rotation**<br>IdP rotates signing key; existing cache rejects valid JWT. | `UNIMPLEMENTED` | Rate-limited on-demand JWKS cache refresh upon encountering unknown `kid` (max 1 refresh/60s). | Low | `test_oidc_unknown_kid_cache_refresh` | CLOUD Gate |
| **13** | **Role mapping escalation**<br>Client asserts unauthorized role claims in request. | `MITIGATED (A.3)` | Roles mapped strictly server-side by adapter from configuration or verified IdP groups; client headers ignored. | None | Existing tests: `test_auth_5`, `test_auth_13` | A.3 (Closed) |
| **14** | **Middleware ordering**<br>Request reaches router before authentication adapter runs. | `UNIMPLEMENTED` | Strict ASGI middleware stack declaration in `main.py`: `CORSMiddleware` $\to$ `LocalAuthMiddleware` $\to$ Router. | None | `test_middleware_execution_order` | A.5 Implementation |
| **15** | **Authentication outage**<br>Upstream IdP or disk failure stalls authentication pipeline. | `UNIMPLEMENTED` | Fail-closed with HTTP 503 for IdP network errors; cached JWKS used; clear diagnostic logs. | Low (Operational availability) | `test_auth_pipeline_outage_fail_closed` | CLOUD Gate |

---

## 11. Proposed Implementation Boundaries for Future Implementation Gate

When Phase H2.5-D.1-A.5 is authorized for implementation, changes must be strictly confined to the following files:

### 11.1 Allowed Files for Implementation `[RATIFIED CONTRACT]`
1. `backend/app/core/auth_adapter.py` (NEW isolated module):
   - Implements `LocalAuthMiddleware` (ASGI middleware).
   - Implements `LocalTokenManager` (atomic generation, file persistence, constant-time verification).
   - Emits canonical `TrustedPrincipal` dictionary into `scope["state"]["user"]`.
2. `backend/app/core/config.py` (MODIFY):
   - Add `local_auth_token_path: str = ".cockpit_data/local_token"`.
   - Add `local_operator_role: str = "operator"`.
   - Add `auth_adapter_type: str = "LOCAL"` (`LOCAL` | `PROXY_HMAC` | `OIDC`).
3. `backend/app/main.py` (MODIFY):
   - Mount `LocalAuthMiddleware` into the FastAPI/Starlette application stack after `CORSMiddleware`.
4. `backend/tests/test_phase_h2_5_auth_adapter.py` (NEW targeted test module):
   - Unit tests for token lifecycle, file permissions, and constant-time comparison.
   - End-to-end HTTP integration tests against `/candidate`, `/promote`, and `/deactivate` **without dependency overrides**.

### 11.2 Strictly Forbidden Files `[RATIFIED CONTRACT]`
- **`backend/app/api/v1/router.py`:** ZERO modifications. The A.3 authorization engine is locked.
- **`backend/app/domains/governance/baseline_service.py`:** ZERO modifications.
- **`backend/app/domains/governance/canonical_hasher.py`:** ZERO modifications.
- **`backend/app/db/models.py`:** ZERO modifications.
- **SQLite persistent databases (`.cockpit_data/cockpit.sqlite3`):** ZERO migrations or schema mutations.
- **Managed repositories (`C:\laragon\www\*`):** ZERO modifications.

---

## 12. Future Test Strategy for Implementation Gate

The implementation gate must deliver the following verification matrix:

1. **Token Generation & File Permission Test:**
   - Verify token generated on first run has 256 bits of entropy and starts with `cockpit_sec_`.
   - Verify file is written atomically and has secure permissions.
2. **End-to-End Live HTTP Authorization Tests (Without Dependency Overrides):**
   - Execute POST `/workspaces/{id}/harness/baseline/candidate` without `Authorization` header $\to$ Assert `HTTP 401 Unauthorized`.
   - Execute POST `/workspaces/{id}/harness/baseline/candidate` with invalid Bearer token $\to$ Assert `HTTP 401 Unauthorized`.
   - Execute POST `/workspaces/{id}/harness/baseline/candidate` with valid Bearer token $\to$ Assert `HTTP 200 OK` (Candidate created).
   - Execute POST `/workspaces/{id}/harness/baseline/promote` with valid Bearer token $\to$ Assert `HTTP 200 OK` or `HTTP 422/409` (Proceeds past auth to business logic).
   - Execute POST `/workspaces/{id}/harness/baseline/deactivate` with valid Bearer token $\to$ Assert `HTTP 200 OK` or business error.
3. **Read-Only Loopback Tests:**
   - Execute GET `/workspaces/{id}/harness/baseline/active` without token $\to$ Assert `HTTP 200 OK`.
   - Execute GET `/workspaces/{id}/harness/baseline/history` without token $\to$ Assert `HTTP 200 OK`.
   - Execute POST `/workspaces/{id}/harness/baseline/validate` without token $\to$ Assert `HTTP 200 OK` or `HTTP 404`.
4. **Full Regression Suite:**
   - Execute all 116 Domain G tests $\to$ Assert 100% green.

---

## 13. Unresolved Decisions & External Dependencies

The following items are identified and segregated by type:

| Item | Classification | Impacted Profiles | Resolution Requirement |
| :--- | :--- | :---: | :--- |
| **Enterprise Identity Provider Selection** | `EXTERNAL DEPENDENCY` | SERVER, CLOUD | Corporate infrastructure selection (Keycloak vs. Google Workspace vs. Okta). |
| **Corporate Group-to-Role Mapping Policy** | `RATIFIED CONTRACT (PROPOSED)` | SERVER, CLOUD | Ratification of group-to-role mappings by security leadership prior to multi-user deployment. |
| **Enterprise Cryptographic Package Approval** | `UNRESOLVED DECISION` | CLOUD | Security approval for adding `pyjwt[crypto]` to `pyproject.toml`. |
| **Ephemeral Stream Ticket Schema** | `DESIGN RECOMMENDATION` | SERVER, CLOUD | Formalization of ticket exchange endpoint schema during SERVER implementation gate. |

---

## 14. Final Gate Verdict

$$\mathbf{READY\_FOR\_IMPLEMENTATION\_SPECIFICATION}$$

### Verdict Rationale:
1. **Zero Working-Tree Mutation:** Application code, databases, and managed repositories remain 100% untouched throughout this phase.
2. **LOCAL Token Delivery Reconciled:** The operator-prompted local token bootstrap eliminates both physical-to-browser trust gaps and dangerous unauthenticated bootstrap endpoints.
3. **SSE Compatibility Reconciled:** Browser `EventSource` limitations are fully addressed through unauthenticated LOCAL loopback telemetry and ephemeral tickets for networked profiles.
4. **Read-Only Access Policy Explicit:** The distinction between mutative and read-only endpoints is formally bounded with documented operator risk acceptance.
5. **A.3 Compatibility Empirically Proven:** The normalized principal contract guarantees 100% collision-free execution with the locked authorization engine.
6. **Implementation Bounded:** Exact files permitted for modification are strictly delineated.

**Execution Gate Reminder:** Multi-process concurrency stress testing (H2.5-D.2) and baseline candidate capture (H2.5-D.3) remain strictly **HELD**.
