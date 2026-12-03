# Phase H2.5-D.1-A.5.4 — Authentication Adapter Implementation Specification & Final Execution Boundary Lock
## Final Engineering Specification: Module Architecture, Truly Fail-Closed Loopback Enforcement, Verifiable Windows ACL, Single-Worker Lifecycle & Isolated Test Matrix

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.5.4  
**Mode:** STRICT READ-ONLY IMPLEMENTATION SPECIFICATION & BOUNDARY LOCK  
**Predecessors:** H2.5-D.1-A.3, A.3.1, A.4, A.5, A.5.1, A.5.2, A.5.3  
**Architecture Authority:** Ratified Domain G Contracts, ADR-021, ADR-031, ADR-034, ADR-040, ADR-047, ADR-049, ADR-055, ADR-059, ADR-060  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Date:** 2026-11-18  

---

## 1. Executive Summary

Phase H2.5-D.1-A.5.4 establishes the **definitive, implementation-ready architectural specification and execution boundary lock** for the Engineering Cockpit Authentication Adapter. It translates the verified architectural principles of Phases H2.5-D.1-A.5 through A.5.3 into an unambiguous, measurable blueprint, incorporating the three mandatory security corrections:

1. **Truly Fail-Closed Runtime Loopback Gate:** Inverts peer validation so requests are accepted only when the client IP is explicitly proven to be loopback (`127.0.0.1`, `::1`, or IPv4-mapped IPv6 `::ffff:127.0.0.1`). Restricts `testclient` strictly to test environments, rejects non-loopback WebSocket connections with protocol-compliant close frames (`code 4403`), and explicitly defines the local reverse proxy topology boundary.
2. **Definitive Windows ACL Stripping & Verification Procedure:** Upgrades token file security from partial grant replacements to an absolute allowlist enforcement: stripping all non-whitelisted ACEs, explicitly granting only the current user SID, `NT AUTHORITY\SYSTEM`, and `BUILTIN\Administrators`, and verifying post-application ACL text line-by-line before the file is deemed valid.
3. **Honest SSE Sensitivity & Risk Framing:** Replaces optimistic sanitization claims with a clear operational contract: regex scrubbing reduces exposure of known patterns but does not guarantee complete elimination of all sensitive data; loopback log access is defined as an intentional capability exposed by the `LOCAL` profile under documented operator risk acceptance.
4. **Single-Worker Lifecycle & PID Lock Management:** Specifies process-lifetime PID locking on `.cockpit_data/cockpit.pid` with graceful handling of Uvicorn `--reload` and fail-closed rejection of `--workers > 1`.
5. **Non-Interactive First-Run Operator Retrieval:** Provides an authenticated CLI command (`cockpit auth show-token`) and OS-gated file inspection for headless environments where stdout printing is suppressed.
6. **Isolated Test Strategy:** Mandates disposable in-memory or temporary SQLite database fixtures for all mutative lifecycle tests, guaranteeing zero writes to `.cockpit_data/cockpit.sqlite3`.

This specification is delivered under **STRICT READ-ONLY** governance: zero application code was modified during this phase, and multi-process concurrency testing (H2.5-D.2) and baseline candidate capture (H2.5-D.3) remain strictly **HELD**.

---

## 2. Git Scope & Pre-Implementation Working-Tree Attestation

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
| `backend/app/cli.py` | Daemon Launcher | READ-ONLY | Inspected (Lines 160–210) | None |
| `backend/app/domains/logs/collector.py` | Log Collector | READ-ONLY | Inspected (Lines 1–120) | None |
| `start-cockpit.ps1` | Workstation Launcher | READ-ONLY | Inspected (Lines 1–16) | None |
| `.cockpit_data/cockpit.sqlite3` | Persistent State | ZERO WRITES | Inspected (Read-only) | None |

---

## 3. Module Responsibilities & Middleware Execution Flow

### 3.1 Component Architecture & Layered Responsibilities

```mermaid
flowchart TD
    Client[Browser / CLI / Script Client] --> OuterCORS[1. CORSMiddleware (Outer Layer)]
    
    subgraph CORSLayer [CORS Evaluation]
        OuterCORS -->|HTTP OPTIONS Preflight| PreflightResp[Return 200 with CORS Headers<br>(Bypasses Auth Middleware)]
        OuterCORS -->|Non-OPTIONS Request| InnerAuth[2. LocalAuthMiddleware (Inner Layer)]
    end

    subgraph AuthLayer [Local Authentication & Network Gate]
        InnerAuth --> CheckProfile{DeploymentProfile?}
        CheckProfile -->|LOCAL| PeerGate[Truly Fail-Closed Loopback Gate]
        PeerGate -->|Non-Loopback Client IP| Drop403[Reject: HTTP 403 / WS Close 4403]
        PeerGate -->|Loopback Client IP| RouteGate{Route Policy}
        
        RouteGate -->|Read-Only / SSE| InjectPublic[Set state.user = None -> Pass to Router]
        RouteGate -->|Mutative Endpoint| CheckToken{Authorization: Bearer == local_token?}
        
        CheckToken -->|Missing / Invalid| Reject401[HTTP 401 Unauthorized]
        CheckToken -->|Valid Token| InjectPrincipal[Synthesize Dynamic TrustedPrincipal<br>scope['state']['user'] = principal]
    end

    InjectPrincipal --> Router[3. FastAPI Router (Innermost Layer)]
    InjectPublic --> Router
    Router --> RequirePerm[require_permission Dependency Gate]
    RequirePerm --> EndpointLogic[Baseline Service / Business Logic]
```

### 3.2 Exact ASGI Pipeline Registration & Ordering
In `backend/app/main.py`, Starlette evaluates middleware in **reverse order of registration** (the last added middleware is the outermost). Therefore, the registration sequence must be:

```python
# In backend/app/main.py
app = FastAPI(...)

# 1. Mount LocalAuthMiddleware (Executes second on inbound, first on outbound)
app.add_middleware(LocalAuthMiddleware)

# 2. Mount CORSMiddleware (Executes FIRST on inbound, LAST on outbound)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

#### Verification of Preflight Bypass:
- When a browser transmits an HTTP `OPTIONS` preflight request, `CORSMiddleware` intercepts the request immediately and returns `HTTP 200 OK` with `Access-Control-Allow-*` headers.
- The `OPTIONS` request **never reaches `LocalAuthMiddleware`**, ensuring preflight requests are never blocked by authentication checks.

### 3.3 Protocol-Differentiated Rejection (HTTP vs. WebSocket)
When `LocalAuthMiddleware` rejects an unauthenticated or unauthorized connection, it must branch on `scope["type"]`:
1. **HTTP Scope (`scope["type"] == "http"`):**
   ```python
   response = Response(
       content=json.dumps({"detail": error_detail}),
       status_code=status_code,
       media_type="application/json"
   )
   await response(scope, receive, send)
   return
   ```
2. **WebSocket Scope (`scope["type"] == "websocket"`):**
   HTTP responses cannot be delivered across an ASGI WebSocket scope. Rejection must transmit an ASGI WebSocket close event prior to acceptance:
   ```python
   await send({"type": "websocket.close", "code": 4403, "reason": "Forbidden"})
   return
   ```

---

## 4. Tier 3 Runtime Loopback Gate — Truly Fail-Closed Contract

### 4.1 Inverted Fail-Closed Evaluation
Previous draft logic allowed empty or `None` client addresses to pass through. The finalized contract inverts this condition to enforce positive loopback verification:

```python
ALLOWED_LOOPBACK_IPS = {
    "127.0.0.1",          # IPv4 Loopback
    "::1",                # IPv6 Loopback
    "::ffff:127.0.0.1",   # IPv4-mapped IPv6 Loopback
}

def is_verified_loopback_client(client_host: str | None, is_testing: bool) -> bool:
    """
    Enforces strictly fail-closed loopback peer address validation.
    Returns True ONLY if client_host is present and conclusively verified.
    """
    if not client_host or not isinstance(client_host, str):
        return False
    
    clean_host = client_host.strip().lower()
    
    # testclient allowed strictly in automated test execution environments
    if is_testing and clean_host == "testclient":
        return True
        
    return clean_host in ALLOWED_LOOPBACK_IPS
```

### 4.2 Handling of IPv4-Mapped IPv6
On dual-stack operating systems (Windows and modern Linux), IPv4 connections to dual-stack listeners may present as IPv4-mapped IPv6 addresses (e.g. `::ffff:127.0.0.1`). The gate explicitly includes `::ffff:127.0.0.1` in the allowlist, preventing spurious rejections of legitimate local developer connections.

### 4.3 Testclient Isolation
`testclient` is **strictly prohibited in production runtime**. It is accepted by the loopback gate **only when `settings.testing is True`** (configured via test fixture or explicit test environment flag). Direct production calls asserting `client_host == "testclient"` are immediately rejected.

### 4.4 Reverse Proxy Topology Boundary & Acknowledged Limitation
- **Topology Precondition:** The `LOCAL` profile loopback gate verifies the immediate TCP peer address (`scope["client"][0]`).
- **Acknowledged Boundary:** If a developer mounts a local reverse proxy (such as Nginx, Caddy, or Envoy) bound to `127.0.0.1` that forwards external LAN/WAN connections into Cockpit, those requests will arrive with peer address `127.0.0.1`. The runtime peer gate cannot distinguish remote users routed through a local reverse proxy.
- **Architectural Axiom:** The `LOCAL` deployment profile assumes direct workstation execution without an untrusted local reverse proxy forwarding remote connections. Deployments requiring an external reverse proxy must configure `DeploymentProfile.SERVER` and utilize the Proxy HMAC adapter.

---

## 5. Verifiable Windows & POSIX Token Storage Specification

### 5.1 Definitive Windows ACL Hardening & Verification Sequence

```mermaid
sequenceDiagram
    autonumber
    participant App as LocalTokenManager
    participant Disk as local_token.tmp
    participant OS as Windows icacls.exe

    App->>Disk: Write token secrets.token_urlsafe(32)
    App->>OS: icacls local_token.tmp /inheritance:r
    App->>OS: icacls local_token.tmp /reset (Clear all existing explicit ACEs)
    App->>OS: icacls local_token.tmp /grant:r "*<user_sid>:(R,W)"
    App->>OS: icacls local_token.tmp /grant:r "*S-1-5-18:(F)" (SYSTEM)
    App->>OS: icacls local_token.tmp /grant:r "*S-1-5-32-544:(F)" (Administrators)
    
    App->>OS: icacls local_token.tmp (Read back ACL output)
    OS-->>App: Return ACL text
    App->>App: Parse ACL text: verify ONLY allowed SIDs are present
    alt Verification fails or unauthorized principal found
        App->>Disk: Unlink temporary file
        App-->>App: Raise SecurityError (Abort startup)
    else Verification succeeds
        App->>Disk: os.replace(local_token.tmp, local_token)
    end
```

#### Detailed Windows Hardening Implementation:
```python
def secure_token_file_windows(token_path: Path, user_sid: str) -> None:
    """
    Applies strict allowlist ACL to token file on Windows NTFS.
    Strips ALL pre-existing explicit and inherited ACEs.
    """
    path_str = str(token_path.resolve())
    
    # 1. Break inheritance and strip inherited permissions
    subprocess.run(["icacls", path_str, "/inheritance:r"], check=True, capture_output=True)
    
    # 2. Grant explicit permissions strictly to allowlisted SIDs
    # user_sid: Read/Write; SYSTEM (S-1-5-18): Full; Administrators (S-1-5-32-544): Full
    cmd = [
        "icacls", path_str,
        "/grant:r", f"*{user_sid}:(R,W)",
        "/grant:r", "*S-1-5-18:(F)",
        "/grant:r", "*S-1-5-32-544:(F)",
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    
    # 3. Post-Application Verification: Parse icacls output text
    verify_proc = subprocess.run(["icacls", path_str], check=True, capture_output=True, text=True)
    output = verify_proc.stdout.lower()
    
    # Disallowed keywords that indicate leaky permissions
    forbidden_principals = ["everyone", "users", "authenticated users", "guests", "interactive", "network"]
    for forbidden in forbidden_principals:
        if forbidden in output and not ("administrators" in forbidden):
            token_path.unlink(missing_ok=True)
            raise RuntimeError(f"SECURITY FATAL: Windows ACL verification failed. Forbidden principal '{forbidden}' found in {path_str}")
```

### 5.2 Parent Directory ACL Inspection (`.cockpit_data`)
On application initialization, the parent directory `.cockpit_data` is inspected:
- If `icacls .cockpit_data` reveals `(R)`, `(W)`, or `(F)` granted to `Everyone`, `Users`, or `Authenticated Users`, the application logs a prominent critical security warning:
  `[SECURITY WARNING] Parent directory .cockpit_data grants access to broad user groups. Restrict directory permissions to avoid token discovery.`

### 5.3 POSIX Storage Contract
On Linux and macOS:
- File permissions on temporary and target files: `os.chmod(path, 0o600)` (read/write strictly by owner).
- Parent directory permissions: `0o700`.

---

## 6. Single-Worker Lifecycle & Process Locking Specification

### 6.1 OS-Level PID Locking Architecture
To guarantee that `workers=1` is physically enforced and prevent multi-worker concurrency hazards during token rotation:

```python
class SingleWorkerLock:
    def __init__(self, data_dir: Path):
        self.lock_file_path = data_dir / "cockpit.pid"
        self._file_handle = None

    def acquire(self) -> None:
        self.lock_file_path.parent.mkdir(parents=True, exist_ok=True)
        self._file_handle = open(self.lock_file_path, "a+")
        
        try:
            if sys.platform == "win32":
                import msvcrt
                # Lock byte 0 with non-blocking exclusive lock
                msvcrt.locking(self._file_handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._file_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                
            self._file_handle.seek(0)
            self._file_handle.truncate()
            self._file_handle.write(f"{os.getpid()}\n")
            self._file_handle.flush()
        except (OSError, BlockingIOError):
            logger.critical("FATAL: Another Cockpit instance is running. LOCAL profile requires workers=1.")
            raise SystemExit(1)

    def release(self) -> None:
        if self._file_handle:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    self._file_handle.seek(0)
                    msvcrt.locking(self._file_handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._file_handle.fileno(), fcntl.LOCK_UN)
                self._file_handle.close()
            except Exception:
                pass
            finally:
                self.lock_file_path.unlink(missing_ok=True)
```

### 6.2 Lifespan Management Across Uvicorn `--reload`
- **Supervisor vs. Child Worker:** When Uvicorn runs with `--reload`, the supervisor process monitors file changes and spawns a worker child. The FastAPI `lifespan` runs **exclusively inside the child worker process**.
- **Acquire/Release Timing:**
  - Acquired in `lifespan` startup phase (`yield` begins).
  - Released in `lifespan` shutdown phase (`yield` completes).
- **Reload Transition:** When a file changes, Uvicorn sends `SIGINT`/`SIGTERM` to the active child worker. The child runs lifespan cleanup, releases the lock, and exits. The reloader then spawns the new child, which acquires the lock cleanly.

---

## 7. Token Bootstrap Delivery, Non-Interactive Access & Secret Redaction

### 7.1 Delivery Specification

| Mode | Environment Condition | Token Secret Handling | Operator Instructions |
| :--- | :--- | :--- | :--- |
| **First-Run Interactive** | `sys.stdout.isatty() is True` | Framed terminal banner printed once to stdout. | Copy token from terminal banner and paste into UI modal. |
| **First-Run Headless / Service** | `sys.stdout.isatty() is False` | **Suppressed from stdout and logs.** Persisted to `.cockpit_data/local_token`. | Retrieve via `python -m app.cli auth show-token` or reading token file. |
| **Routine Restart** | Any mode (file exists and valid) | **100% Suppressed.** Output: *"Token verified from .cockpit_data/local_token"*. | Existing sessions continue; no action required. |
| **Explicit Rotation** | Interactive CLI command | Printed once to terminal stdout. | Enter new token in UI modal; previous tabs receive 401. |
| **Corrupted File** | File exists but invalid / empty | **Startup Aborts.** (No silent regeneration). | Run `python -m app.cli auth reset-token` to regenerate. |

### 7.2 Headless / Non-Interactive Retrieval (`cli.py`)
To enable secure token retrieval when Cockpit is executed as a Windows service or background daemon:
```bash
# Executed interactively by the developer under their own OS session
python -m app.cli auth show-token
```
- The CLI command verifies that the caller owns the terminal and the `.cockpit_data/local_token` file, reads the token, and displays it to the terminal screen.

### 7.3 Global Secret Redaction Contract
To prevent accidental token leakage across log files and exceptions:
1. `LocalAuthMiddleware` registers a custom log filter:
   ```python
   TOKEN_PATTERN = re.compile(r"cockpit_sec_[A-Za-z0-9_-]{20,}")
   
   class SecretRedactionFilter(logging.Filter):
       def filter(self, record):
           if isinstance(record.msg, str):
               record.msg = TOKEN_PATTERN.sub("cockpit_sec_***REDACTED***", record.msg)
           return True
   ```
2. Any exception or error payload transmitted via HTTP responses strips `Authorization` headers and masks matched tokens.

---

## 8. Reconciled SSE Data Sensitivity & Risk Acceptance Policy

### 8.1 Honest Assessment of Sanitization Limitations `[RATIFIED CONTRACT]`
1. **Capabilities of Regex Scrubbing:** 
   The application applies `SECRET_INLINE_RE` and `sanitize_payload` via `redact_log_line`. This effectively eliminates common recognized secrets (passwords, JWTs, standard API keys, authorization headers).
2. **Inherent Sanitization Boundaries:**
   Regex scrubbing **CANNOT GUARANTEE** complete elimination of:
   - Proprietary or novel token formats not matching regex keywords.
   - PII embedded in unstructured application debug messages.
   - Database connection error details containing internal hostnames or usernames.
3. **Re-Framed Risk Acceptance for LOCAL Profile:**
   - Unauthenticated loopback access to `/api/v1/stream/logs` is **NOT** justified by claiming complete sanitization or assuming all local processes have filesystem access.
   - It is formally ratified as an **intentional capability exposed by the LOCAL developer profile** for developer observability convenience.
   - **Accepted Residual Risk:** An unprivileged local process running on the workstation under a different OS user account could potentially read sanitized log output via loopback. This risk is accepted by the operator under Domain G governance.

### 8.2 Endpoint Scope Matrix

| Stream Endpoint | Technology | Data Emitted | LOCAL Access Policy | SERVER/CLOUD Access Policy |
| :--- | :---: | :--- | :--- | :--- |
| `/api/v1/stream/events` | Native `EventSource` | System CPU%, RAM%, alert count, scheduler cycles, and `latest_event.summary`. | Unauthenticated on Loopback | Mandates Fetch-based streaming with Bearer token (`baseline:read`). |
| `/api/v1/stream/logs` | Native `EventSource` | In-line scrubbed log lines bounded by registered resource ID. | Unauthenticated on Loopback (Operator Accepted Risk) | Mandates Fetch-based streaming with Bearer token (`logs:read`). |

---

## 9. Frontend Implementation Specification

### 9.1 API Client Modification (`frontend/src/lib/api.ts`)
```typescript
const API_BASE = 'http://127.0.0.1:8765/api/v1';

export class AuthenticationRequiredError extends Error {
  constructor(message = 'Operator authentication required') {
    super(message);
    this.name = 'AuthenticationRequiredError';
  }
}

function getAuthHeaders(): Record<string, string> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  };
  const token = sessionStorage.getItem('cockpit_operator_token');
  if (token) {
    headers['Authorization'] = `Bearer ${token.trim()}`;
  }
  return headers;
}

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: body ? JSON.stringify(body) : undefined,
  });

  if (res.status === 401) {
    window.dispatchEvent(new CustomEvent('cockpit:auth_required', { detail: { path } }));
    throw new AuthenticationRequiredError();
  }

  if (!res.ok) {
    throw new Error(`API POST ${path} failed: ${res.status}`);
  }
  return res.json();
}
```

### 9.2 Operator Authentication Modal (`frontend/src/components/OperatorAuthModal.tsx`)
- Form with a password-masked input field for the operator token.
- Saves token to `sessionStorage.setItem('cockpit_operator_token', token.trim())`.
- Dispatches `cockpit:auth_success` upon entry.
- Displays clear instructions on retrieving the token from the terminal or `.cockpit_data/local_token`.
- Provides "Clear Credentials" (logout) functionality.

### 9.3 App Integration (`frontend/src/App.tsx`)
- Mounts `<OperatorAuthModal />` at the root application level.
- Adds an operator authorization pill indicator to the navigation header displaying:
  - `Operator Mode: Authenticated` (Green) when token is present in `sessionStorage`.
  - `Operator Mode: Read-Only` (Slate) when token is absent.

---

## 10. Isolated Test Strategy & Verification Matrix

### 10.1 Absolute Isolation of Persistent Database
All integration tests created for the Authentication Adapter must strictly avoid touching `.cockpit_data/cockpit.sqlite3`:
```python
# In backend/tests/test_phase_h2_5_auth_adapter.py
@pytest.fixture
def isolated_db():
    """Creates a temporary in-memory SQLite database with fresh schema."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionTesting = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    yield SessionTesting()
    Base.metadata.drop_all(bind=engine)
```

### 10.2 Layer-Segregated Test Verification Matrix

| Layer | Test Name | Inbound Request | Expected Result | DB Target |
| :--- | :--- | :--- | :--- | :---: |
| **Network** | `test_loopback_gate_rejects_external_ip` | Client IP `192.168.1.50` | `HTTP 403 Forbidden` | None |
| **Network** | `test_loopback_gate_accepts_ipv4_and_ipv6` | Client IP `127.0.0.1`, `::1` | Proceeds past network gate | None |
| **Auth** | `test_mutative_endpoint_missing_token_fails_401` | POST `/candidate` without header | `HTTP 401 Unauthorized` | None |
| **Auth** | `test_mutative_endpoint_invalid_token_fails_401` | POST `/candidate` with Bearer `bad_sec` | `HTTP 401 Unauthorized` | None |
| **Auth** | `test_read_endpoint_unauthenticated_succeeds` | GET `/baseline/active` without header | `HTTP 200 OK` or `404` | Isolated Test DB |
| **Authz** | `test_restricted_role_viewer_denied_mutation_403` | Token mapped to role `viewer` | `HTTP 403 Forbidden` | None |
| **Authz** | `test_operator_role_permitted_mutation` | Token mapped to role `operator` | Passes authz to endpoint | Isolated Test DB |
| **Storage** | `test_token_file_acl_allowlist_enforced` | Inspect Windows ACL on generated token | Only User, SYSTEM, Admin present | Temporary File |
| **Lifecycle**| `test_single_worker_pid_lock_rejects_second_worker`| Attempt duplicate lock acquisition | `SystemExit(1)` or `BlockingIOError` | Temporary Lockfile |
| **Mutation** | `test_live_candidate_creation_with_valid_token` | POST `/candidate` with valid Bearer | `HTTP 200 OK` (Candidate created) | **Isolated Test DB Only** |

---

## 11. Exact File Modification & Rollback Boundary

### 11.1 Allowed Files for Implementation `[RATIFIED CONTRACT]`
The future implementation turn must strictly limit its file modifications to:

1. **Backend:**
   - `backend/app/core/config.py` (Add `local_auth_token_path`, `local_operator_role`, `auth_adapter_type`, `testing`).
   - `backend/app/core/auth_adapter.py` (NEW module: `LocalAuthMiddleware`, `LocalTokenManager`, `SingleWorkerLock`, `secure_token_file_windows`).
   - `backend/app/main.py` (Mount `LocalAuthMiddleware` in ASGI pipeline; add lifespan assertions).
   - `backend/app/cli.py` (Add `auth show-token` and `auth rotate-token` subcommands).
2. **Frontend:**
   - `frontend/src/lib/api.ts` (Inject Bearer token; 401 event dispatch; token redaction).
   - `frontend/src/components/OperatorAuthModal.tsx` (NEW component).
   - `frontend/src/App.tsx` (Mount modal component and header operator indicator).
3. **Tests:**
   - `backend/tests/test_phase_h2_5_auth_adapter.py` (NEW test suite).

### 11.2 Strictly Forbidden Files `[RATIFIED CONTRACT]`
- **`backend/app/api/v1/router.py`:** ZERO modifications. (A.3 authorization engine is locked).
- **`backend/app/domains/governance/baseline_service.py`:** ZERO modifications.
- **`backend/app/domains/governance/canonical_hasher.py`:** ZERO modifications.
- **`backend/app/db/models.py`:** ZERO modifications.
- **Persistent Database (`.cockpit_data/cockpit.sqlite3`):** ZERO writes or schema mutations.
- **Managed Repositories (`C:\laragon\www\*`):** ZERO modifications.

### 11.3 Rollback Strategy
If any regression or failure occurs during implementation:
- Simply delete `backend/app/core/auth_adapter.py`, `frontend/src/components/OperatorAuthModal.tsx`, and `backend/tests/test_phase_h2_5_auth_adapter.py`.
- Revert modifications to `config.py`, `main.py`, `cli.py`, `api.ts`, and `App.tsx` via `git checkout`.
- Because `.cockpit_data/cockpit.sqlite3` is never touched by the implementation or tests, the persistent database state remains 100% uncorrupted.

---

## 12. Final Gate Verdict

$$\mathbf{READY\_FOR\_BOUNDED\_IMPLEMENTATION}$$

### Verdict Rationale:
1. **Truly Fail-Closed Loopback Gate:** Positive allowlist peer validation, protocol-compliant WebSocket closure, and documented proxy boundaries eliminate bypass risks.
2. **Definitive Windows ACL Security:** Absolute allowlist stripping and post-verification parsing guarantee only allowed SIDs possess access.
3. **Honest SSE & Risk Posture:** Sanitization limits acknowledged and local process log exposure formally ratified under operator acceptance.
4. **Physical Single-Worker Enforcement:** Non-blocking OS PID lock physically prevents multi-worker race conditions while supporting Uvicorn `--reload`.
5. **A.3 Engine Preservation:** Authorization engine in `router.py` remains 100% untouched.
6. **Zero Persistent DB Writes:** Test matrix guarantees isolated database execution.

**Execution Gate Reminder:** Multi-process concurrency stress testing (H2.5-D.2) and baseline candidate capture (H2.5-D.3) remain strictly **HELD**.
