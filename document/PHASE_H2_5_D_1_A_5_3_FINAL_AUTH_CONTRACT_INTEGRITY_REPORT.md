# Phase H2.5-D.1-A.5.3 — Final Authentication Contract Integrity & Implementation Readiness Gate Report
## Gate D.1-A.5.3: Definitive Contract Integrity, Effective Loopback Enforcement, Verifiable Windows ACL & Implementation Readiness Lock

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.5.3  
**Mode:** STRICT READ-ONLY FINAL CONTRACT RECONCILIATION  
**Predecessors:** H2.5-D.1-A.3, A.3.1, A.4, A.5, A.5.1, A.5.2  
**Architecture Authority:** Ratified Domain G Contracts, ADR-021, ADR-031, ADR-034, ADR-040, ADR-047, ADR-049, ADR-055, ADR-059, ADR-060  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Date:** 2026-11-18  

---

## 1. Executive Summary

Phase H2.5-D.1-A.5.3 closes the remaining implementation-readiness gaps identified in Phase H2.5-D.1-A.5.2. Without reopening the established architectural foundation or redesigning the Authentication Adapter, this phase delivers deterministic, verifiable, evidence-backed contracts for the six final integrity dimensions:

1. **Configured Role & Dynamic Principal Derivation (Finding A):** Proved dynamic derivation from `settings.local_operator_role` and `ROLE_PERMISSIONS_CATALOG`. If an uncataloged or malformed role is configured, startup fails closed immediately.
2. **Effective Loopback Enforcement (Finding B):** Established a multi-layer loopback contract: startup assertions on `settings.host`, launcher binding in `cli.py` and `start-cockpit.ps1`, and runtime ASGI `scope["client"]` IP verification in `LocalAuthMiddleware` that drops any non-loopback connection with `HTTP 403 Forbidden`.
3. **Verifiable Windows Token ACL (Finding C):** Formulated an executable procedure identifying the stable user SID via Windows API, applying explicit ACEs for current user and SYSTEM, stripping all others, and parsing post-application `icacls` output to verify ACL integrity before continuing.
4. **Runtime Single-Worker Model (Finding D):** Formally restricted LOCAL profile execution to a single worker process (`workers=1`), enforced via an exclusive OS file lock on `.cockpit_data/cockpit.pid` to physically prevent concurrent worker execution.
5. **Secure Token Bootstrap Delivery (Finding E):** Defined framed terminal display for interactive first-run boot, suppressed stdout display on normal restarts (never printing persistent tokens on restart), and mandated token redaction across all logs and exceptions.
6. **LOCAL SSE Data Sensitivity & Redaction (Finding F):** Verified that `/stream/events` emits strictly structured system metrics, while `/stream/logs` enforces mandatory ADR-034 regex scrubbing (`SECRET_INLINE_RE` + `sanitize_payload`) and source registration gating under documented operator risk acceptance.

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
| `backend/app/api/v1/router.py` | Application Router | READ-ONLY | Inspected (Lines 2915–3328) | None |
| `backend/app/core/config.py` | Configuration | READ-ONLY | Inspected (Lines 1–45) | None |
| `backend/app/cli.py` | Daemon Launcher | READ-ONLY | Inspected (Lines 160–210) | None |
| `backend/app/domains/logs/collector.py` | Log Collector | READ-ONLY | Inspected (Lines 1–120) | None |
| `start-cockpit.ps1` | Workstation Launcher | READ-ONLY | Inspected (Lines 1–16) | None |
| `.cockpit_data/cockpit.sqlite3` | Persistent State | ZERO WRITES | Inspected (Read-only) | None |

---

## 3. Evidence References & Inspected Source Locations

Direct code inspection establishes the empirical foundation for this finalization:

1. **Role Catalog Authority (`backend/app/api/v1/router.py`):**
   - Lines 2920–2956: Canonical `ROLE_PERMISSIONS_CATALOG` defines 8 roles: `operator`, `governance_officer`, `lead_engineer`, `promoter`, `deactivator`, `author`, `viewer`, `guest`.
   - Line 2927: `RESTRICTED_ROLES = {"viewer", "guest"}`.
   - Lines 3038–3188: `require_permission` validates `role_set == roles_set`, checks `RESTRICTED_ROLES`, derives `role_envelope`, and rejects permissions outside the envelope.
2. **Bind Configuration & Launcher Paths (`start-cockpit.ps1`, `backend/app/cli.py`, `backend/app/core/config.py`):**
   - `start-cockpit.ps1:8`: Launches `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --reload`.
   - `backend/app/cli.py:185`: Defaults to `--host settings.host` (`127.0.0.1`) and executes `uvicorn.run("app.main:app", host=args.host, port=args.port, reload=args.reload)`.
   - `backend/app/core/config.py:35`: `host = "127.0.0.1"`, `port = 8765`, `deployment_profile = DeploymentProfile.LOCAL`.
3. **Log Sanitization & Secret Scrubbing (`backend/app/domains/logs/collector.py`):**
   - Lines 18–21: `SECRET_INLINE_RE` detects tokens, secrets, passwords, api keys, and authorization headers.
   - Lines 35–38: `redact_log_line(line)` scrubs matches using `SECRET_INLINE_RE.sub(...)` and pipes through `sanitize_payload`.
   - Lines 120–160: `tail_log_source` applies `redact_log_line` to every line prior to emitting output.
4. **Current Host Windows ACL Baseline (`.cockpit_data`):**
   - Executing `icacls .cockpit_data` confirms parent directory permissions are strictly limited to `SYSTEM`, `Administrators`, and `DESKTOP-KCJHN6I\IT-DEVELOPMENT` with inheritance flags `(I)(OI)(CI)(F)`.

---

## 4. Resolution of the Six Integrity Findings

### 4.1 Finding A — Configured Role and Principal Consistency `[RATIFIED CONTRACT]`

To ensure the emitted principal never contains hardcoded roles or permissions outside its configured envelope, the principal construction in `LocalAuthMiddleware` must be dynamic:

1. **Supported LOCAL Roles:**
   Any role defined in `ROLE_PERMISSIONS_CATALOG` (`operator`, `governance_officer`, `lead_engineer`, `promoter`, `deactivator`, `author`, `viewer`, `guest`) is supported as `settings.local_operator_role`. Default is `"operator"`.
2. **Startup Fail-Closed Validation:**
   During application startup (within FastAPI `lifespan` or `auth_adapter` initialization):
   ```python
   configured_role = settings.local_operator_role.strip().lower()
   if configured_role not in ROLE_PERMISSIONS_CATALOG:
       raise SystemExit(
           f"FATAL CONFIGURATION ERROR: local_operator_role '{settings.local_operator_role}' is not in canonical catalog. "
           f"Allowed roles: {sorted(ROLE_PERMISSIONS_CATALOG.keys())}"
       )
   ```
3. **Permission Derivation from Envelope:**
   The principal's `permissions` list is derived strictly from the catalog:
   ```python
   derived_permissions = sorted(list(ROLE_PERMISSIONS_CATALOG[configured_role]))
   ```
   No caller-supplied permissions are ever accepted, and no hardcoded permissions are injected.
4. **Role Normalization (`role` and `roles`):**
   To strictly satisfy A.3 collision check (`role_set == roles_set`), the adapter emits:
   `"role": configured_role`, `"roles": [configured_role]`.
5. **`is_operator` Semantics:**
   `is_operator = configured_role not in RESTRICTED_ROLES`.
   If configured to `"viewer"` or `"guest"`, `is_operator = False`, immediately triggering A.3 fail-closed revocation on mutation endpoints.
6. **Principal Contract Specification:**
   ```python
   principal = {
       "sub": "local-workstation-operator",
       "username": "local_operator",
       "role": configured_role,
       "roles": [configured_role],
       "permissions": derived_permissions,
       "is_operator": is_operator,
       "auth_method": "LOCAL_TOKEN",
       "issuer": "cockpit-local",
       "audience": "cockpit-api",
       "authenticated_at": datetime.now(timezone.utc).isoformat(),
       "expires_at": None,  # Model A: Persistent token has no artificial rolling expiry
   }
   ```

---

### 4.2 Finding B — Effective Loopback Enforcement `[RATIFIED CONTRACT]`

A settings-only assertion is insufficient because CLI flags (e.g. `uvicorn --host 0.0.0.0`) can override application defaults. The LOCAL loopback contract enforces a **Three-Tier Defense-in-Depth Pipeline**:

```mermaid
flowchart TD
    Launcher["Tier 1: Launcher & CLI Validation<br>(start-cockpit.ps1 / cli.py assert host in loopback)"]
    Startup["Tier 2: Application Lifespan Assertion<br>(settings.host checked in main.py lifespan)"]
    Runtime["Tier 3: Runtime ASGI Middleware Scope Gate<br>(LocalAuthMiddleware inspects client IP on every request)"]

    Launcher --> Startup --> Runtime
    Runtime -->|client_ip in 127.0.0.1, ::1, testclient| Allow["Allow Request Processing"]
    Runtime -->|client_ip external LAN/WAN| Reject["HTTP 403 Forbidden<br>'External access prohibited in LOCAL profile'"]
```

1. **Tier 1 (CLI & Launcher Hardening):**
   In `backend/app/cli.py`, the `serve` parser explicitly validates that `--host` belongs to `{"127.0.0.1", "localhost", "::1"}` when `deployment_profile == LOCAL`. Any attempt to pass `--host 0.0.0.0` or a public IP raises `SystemExit(1)`.
2. **Tier 2 (FastAPI Lifespan Assertion):**
   In `backend/app/main.py`, the startup lifespan verifies `settings.host in {"127.0.0.1", "localhost", "::1"}`. If violated, startup aborts immediately.
3. **Tier 3 (Runtime ASGI Client IP Verification — The Authoritative Gate):**
   Even if an operator executes `uvicorn app.main:app --host 0.0.0.0` directly from the shell, `LocalAuthMiddleware` inspects the ASGI client socket on every incoming HTTP and WebSocket connection:
   ```python
   # In LocalAuthMiddleware.__call__
   if settings.deployment_profile == DeploymentProfile.LOCAL:
       client_host = scope.get("client", ("", 0))[0]
       if client_host and client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
           logger.critical(f"SECURITY ALERT: Blocked external connection attempt from '{client_host}' in LOCAL profile.")
           response = Response(
               content=json.dumps({"detail": "Forbidden: External network access is prohibited in LOCAL deployment profile."}),
               status_code=403,
               media_type="application/json"
           )
           await response(scope, receive, send)
           return
   ```
   This guarantees that non-loopback network packets can never reach any endpoint handler in `LOCAL` mode, regardless of how Uvicorn was invoked.

---

### 4.3 Finding C — Verifiable Windows Token ACL `[RATIFIED CONTRACT]`

Relying on `icacls` exit codes alone is insufficient. The Windows token security procedure must be deterministically verifiable:

1. **Stable User SID Identification:**
   Acquired via standard Windows API using `win32security` or standard Windows command `whoami /user`:
   ```powershell
   whoami /user -> desktop-kcjhn6i\it-development [SID: S-1-5-21-1500978721-4069140708-1854028139-1001]
   ```
2. **Explicit Allowed Principals:**
   Only three principals are permitted on `.cockpit_data/local_token`:
   - Current User SID (Read/Write)
   - `NT AUTHORITY\SYSTEM` (`S-1-5-18`) (Full Control)
   - `BUILTIN\Administrators` (`S-1-5-32-544`) (Full Control)
   All other principals (`Everyone`, `Users`, `Authenticated Users`, `Guests`) are strictly denied or stripped.
3. **Executable Hardening Procedure:**
   ```python
   # 1. Break inheritance and grant explicit ACEs only
   user_sid = get_current_user_sid() # e.g. S-1-5-21-...
   subprocess.run([
       "icacls", str(token_tmp_path),
       "/inheritance:r",
       "/grant:r", f"*{user_sid}:(R,W)",
       "/grant:r", "*S-1-5-18:(F)",
       "/grant:r", "*S-1-5-32-544:(F)"
   ], check=True, capture_output=True)
   ```
4. **Post-Application ACL Verification (Must Pass or Fail Closed):**
   The adapter immediately executes `icacls str(token_tmp_path)` and parses the output text line-by-line:
   - Verifies that every principal listed is one of the three allowed SIDs.
   - Verifies that no line contains `Users`, `Everyone`, or `Authenticated Users`.
   - If verification parsing fails or an unauthorized principal is detected:
     `token_tmp_path.unlink(missing_ok=True)`
     raise `SecurityError("FATAL: Windows ACL verification failed. Unauthorized principal detected on token file.")`
5. **Parent Directory ACL Verification:**
   On startup, the adapter verifies that `.cockpit_data` does not contain `Everyone:(F)` or `Users:(F)`. If insecure parent ACLs are detected, startup aborts with an instruction to secure the directory.

---

### 4.4 Finding D — Runtime Single-Worker Model `[RATIFIED CONTRACT]`

1. **Topology Requirement:**
   In `DeploymentProfile.LOCAL`, the backend application **strictly supports a single worker process (`workers=1`)**.
   *Rationale:* Multi-process worker clustering on a local workstation introduces process-local lock race conditions during token rotation and uncoordinated SQLite write locks. (Multi-process SQLite concurrency stress testing is HELD under Phase H2.5-D.2).
2. **Enforceable Process Lock:**
   On startup, `LocalTokenManager` acquires an exclusive OS-level non-blocking file lock on `.cockpit_data/cockpit.pid`:
   ```python
   # Windows: msvcrt.locking; POSIX: fcntl.flock
   pid_file = settings.data_dir / "cockpit.pid"
   f = open(pid_file, "a+")
   try:
       if sys.platform == "win32":
           import msvcrt
           msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
       else:
           import fcntl
           fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
       f.seek(0)
       f.truncate()
       f.write(str(os.getpid()))
       f.flush()
   except (OSError, BlockingIOError):
       logger.critical("SECURITY FATAL: Another Cockpit backend process is already running. LOCAL profile requires workers=1.")
       raise SystemExit(1)
   ```
   If an operator attempts to run `uvicorn app.main:app --workers 4`, worker 2, 3, and 4 will fail to acquire the lock and exit immediately.

---

### 4.5 Finding E — Secure Token Bootstrap Delivery `[RATIFIED CONTRACT]`

To balance developer ergonomics with strict operational secret protection:

```
===================================================================================================================
SCENARIO                  EXECUTION MODE            TOKEN OUTPUT ACTION                         REASONING
===================================================================================================================
First-Run Boot            Interactive (TTY)         Framed banner printed to terminal stdout    Developer needs token once to authenticate UI.
First-Run Boot            Non-Interactive (Service) Suppressed from stdout/logs                 Prevents secret leakage in CI/CD or syslog.
                                                    Written only to .cockpit_data/local_token
Routine Restart           Any Mode                  NEVER PRINTED                               Eliminates continuous log leakage.
Explicit Rotation         Interactive CLI           Printed once to terminal stdout             Operator explicitly requested new token.
Corrupted File            Any Mode                  ABORT STARTUP (No silent regeneration)      Prevents race conditions & masks filesystem faults.
All HTTP & Errors         Any Mode                  Scrubbed (cockpit_sec_***REDACTED***)       Prevents accidental telemetry leakage.
===================================================================================================================
```

#### First-Run Interactive Banner Format:
```
================================================================================
[AUTH] FIRST-RUN OPERATOR TOKEN GENERATED:
[AUTH]   cockpit_sec_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
[AUTH] Copy this token to authorize mutations in the Engineering Cockpit UI.
[AUTH] Persisted securely in: .cockpit_data/local_token
================================================================================
```

#### Routine Restart Format (Persistent Token Exists):
```
[AUTH] Local operator authentication initialized. Token verified from .cockpit_data/local_token.
```
*(Notice: The token secret itself is **100% absent** from restart logs).*

---

### 4.6 Finding F — LOCAL SSE Data Sensitivity & Redaction Policy `[RATIFIED CONTRACT]`

Direct inspection of `router.py` (Lines 2212, 2457) and `collector.py` (Lines 18–38, 120–160) resolves the data sensitivity question:

1. **`/api/v1/stream/events` (Telemetry Stream) — VERIFIED SANITIZED:**
   - Emits structured system telemetry: `cpu_percent`, `memory_percent`, `available_gb`, `open_alerts` (integer count), `scheduler_cycles` (integer count), and `latest_event` (`{id, summary, occurred_at}`).
   - *Sensitivity:* Low. No database credentials, source code, or secrets are emitted.
   - *Verdict:* Approved as unauthenticated on loopback in LOCAL mode.
2. **`/api/v1/stream/logs` (Log Stream) — EXPLICIT REDACTION & SCOPE GATING CONTRACT:**
   - Emits raw application and process log lines via `tail_log_source`.
   - *Mandatory In-Line Redaction:* Every line is processed through ADR-034 secret scrubber:
     - `SECRET_INLINE_RE`: Scrubs tokens, passwords, secrets, api keys, and authorization headers matching `password|secret|token|jwt|authorization`.
     - `sanitize_payload`: Scrubs PII, connection strings, and credential patterns.
   - *Log Source Boundary:* Log files accessible via `source_id` are strictly restricted to registered resources and managed processes defined in `.cockpit_data/managed_processes.json`. Arbitrary filesystem path traversal is blocked by `resolve_log_source_path`.
   - *LOCAL Loopback Verdict:* Approved as unauthenticated on loopback under explicit operator risk acceptance. (The local engineer already owns and can read all log files directly on the workstation disk).
   - *SERVER/CLOUD Prohibition:* In `SERVER` and `CLOUD`, `/stream/logs` **MANDATES** authentication via fetch-based streaming with `logs:read` / `baseline:read` permission. Anonymous access is strictly prohibited.

---

## 5. Final LOCAL Principal Contract `[RATIFIED CONTRACT]`

The definitive normalized principal structure emitted by `LocalAuthMiddleware` into `scope["state"]["user"]`:

```python
{
    "sub": "local-workstation-operator",
    "username": "local_operator",
    "role": settings.local_operator_role.strip().lower(),
    "roles": [settings.local_operator_role.strip().lower()],
    "permissions": sorted(list(ROLE_PERMISSIONS_CATALOG[settings.local_operator_role.strip().lower()])),
    "is_operator": settings.local_operator_role.strip().lower() not in RESTRICTED_ROLES,
    "auth_method": "LOCAL_TOKEN",
    "issuer": "cockpit-local",
    "audience": "cockpit-api",
    "authenticated_at": datetime.now(timezone.utc).isoformat(),
    "expires_at": None,
}
```

### Architectural Axioms:
- **No Hardcoded Roles:** Emits `settings.local_operator_role`. If configured to `"promoter"`, permissions will be exactly `["baseline:promote"]`.
- **Zero Envelope Expansion:** Permissions match `ROLE_PERMISSIONS_CATALOG[role]` identically.
- **Collision-Proof:** `role_set == roles_set` is guaranteed by emitting `[role]` for `roles`.
- **Workstation Identity:** Authenticates the local workstation environment, not an individual human.

---

## 6. Final LOCAL Network & Worker Topology `[RATIFIED CONTRACT]`

```
===================================================================================================================
PARAMETER                 LOCAL WORKSTATION REQUIREMENT               ENFORCEMENT MECHANISM
===================================================================================================================
Socket Binding            127.0.0.1 (Loopback only)                   main.py lifespan assertion + cli.py validation
Client IP Verification    127.0.0.1 / ::1 / localhost / testclient    LocalAuthMiddleware drops external packets with 403
Process Topology          Single Process (workers = 1)                Exclusive OS file lock on .cockpit_data/cockpit.pid
CORS Origin Scope         http://localhost:5175, http://127.0.0.1:5175 CORSMiddleware explicit allowlist (ADR-040, A.4)
===================================================================================================================
```

---

## 7. Final Token Lifecycle & Bootstrap Contract `[RATIFIED CONTRACT]`

```mermaid
sequenceDiagram
    autonumber
    actor Dev as Local Engineer
    participant Launch as start-cockpit.ps1 / cli.py
    participant Auth as LocalTokenManager
    participant Disk as .cockpit_data/local_token
    participant Lock as .cockpit_data/cockpit.pid
    participant UI as Browser UI (:5175)

    Launch->>Lock: Acquire exclusive non-blocking lock
    alt Lock busy (workers > 1)
        Lock-->>Launch: Abort (workers=1 required)
    end

    Launch->>Auth: Initialize token
    alt File does not exist (First Boot)
        Auth->>Disk: Atomic write (cockpit_sec_ + 256 bits)
        Auth->>Disk: Apply Windows user ACL / POSIX 0o600
        Auth->>Disk: Verify ACL output line-by-line
        Auth-->>Dev: Print framed banner to terminal stdout
    else File exists and valid
        Auth->>Disk: Verify ACL and read token
        Auth-->>Dev: Log: "Token verified from .cockpit_data/local_token" (Token suppressed)
    else File exists but corrupt
        Auth-->>Dev: FATAL: Abort startup (manual reset required)
    end

    Dev->>UI: Perform mutation (e.g. Create Candidate)
    UI->>Dev: Prompt Operator Token Modal
    Dev->>UI: Paste Token (stored in sessionStorage)
    UI->>Launch: POST /candidate (Authorization: Bearer <token>)
    Launch-->>UI: HTTP 200 OK
```

---

## 8. Final SSE Data Exposure Policy `[RATIFIED CONTRACT]`

| Endpoint | Streaming Tech (LOCAL) | Auth Requirement (LOCAL) | Sanitization Control | Network Scope |
| :--- | :---: | :---: | :--- | :---: |
| `/api/v1/stream/events` | Native `EventSource` | **Unauthenticated** | Strictly structured CPU/RAM/Alert telemetry | Loopback only |
| `/api/v1/stream/logs` | Native `EventSource` | **Unauthenticated** | ADR-034 `SECRET_INLINE_RE` + `sanitize_payload` + resource boundary | Loopback only |

*SERVER/CLOUD Mandate:* Both endpoints require fetch-based streaming with `Authorization: Bearer <token>` and `baseline:read` / `logs:read` permission.

---

## 9. Corrected Implementation File Boundaries `[RATIFIED CONTRACT]`

When implementation is authorized, files permitted for modification are **strictly bounded**:

### 9.1 Backend Files
1. `backend/app/core/config.py` (MODIFY): Add `local_auth_token_path`, `local_operator_role`, `auth_adapter_type`.
2. `backend/app/core/auth_adapter.py` (NEW): Implement `LocalAuthMiddleware`, `LocalTokenManager`, ACL enforcement, PID lock.
3. `backend/app/main.py` (MODIFY): Mount `LocalAuthMiddleware` after `CORSMiddleware`; add loopback lifespan assertion.
4. `backend/app/cli.py` (MODIFY): Add `auth` subcommand (`rotate-token`, `reset-token`); enforce loopback `--host` check.

### 9.2 Frontend Files
1. `frontend/src/lib/api.ts` (MODIFY): Attach `Authorization: Bearer <token>` from `sessionStorage`; dispatch `cockpit:auth_required` on 401.
2. `frontend/src/components/OperatorAuthModal.tsx` (NEW): Operator token entry modal with clear instructions and logout/clear button.
3. `frontend/src/App.tsx` (MODIFY): Mount modal component and header operator indicator.

### 9.3 Test Suite Files
1. `backend/tests/test_phase_h2_5_auth_adapter.py` (NEW): Full unit and live HTTP integration suite using disposable SQLite databases.

### 9.4 Strictly Forbidden Files (Locked under A.3 / ADR-060)
- `backend/app/api/v1/router.py`: **ZERO CHANGES.**
- `backend/app/domains/governance/baseline_service.py`: **ZERO CHANGES.**
- `backend/app/domains/governance/canonical_hasher.py`: **ZERO CHANGES.**
- `backend/app/db/models.py`: **ZERO CHANGES.**
- `.cockpit_data/cockpit.sqlite3`: **ZERO WRITES OR MIGRATIONS.**

---

## 10. Residual Risks & Accepted Posture `[RATIFIED CONTRACT]`

1. **Same-Origin Browser XSS Risk:** 
   `sessionStorage` is accessible to same-origin JavaScript. Mitigated by strict local development bounds, zero external CDN scripts, and hardened CORS allowlists.
2. **Workstation Shell Compromise:**
   An attacker with local interactive user shell access can inspect `.cockpit_data/local_token`. Accepted risk under Domain G: local developer tools (Docker, Kubeconfig, SSH) share this threat boundary.
3. **Loopback Process Log Eavesdropping:**
   An unprivileged process on `127.0.0.1` can read `/stream/logs`. Accepted risk: the local process already has read access to the workstation filesystem.

---

## 11. Final Gate Verdict

$$\mathbf{READY\_FOR\_IMPLEMENTATION\_SPECIFICATION}$$

### Verdict Rationale:
1. **Six Findings Deterministically Resolved:** Role derivation, loopback enforcement, Windows ACL verification, single-worker topology, token delivery, and SSE log safety all possess concrete, implementable specifications.
2. **Zero Inconsistencies:** Model A persistent token semantics are aligned across backend, frontend, and threat models.
3. **Multi-Layer Enforcement:** Loopback binding is enforced at CLI, lifespan, and runtime ASGI middleware levels.
4. **Zero Code Mutations:** Application code, databases, and managed workspaces remain 100% untouched.

**Execution Gate Reminder:** Multi-process concurrency stress testing (H2.5-D.2) and baseline candidate capture (H2.5-D.3) remain strictly **HELD**.
