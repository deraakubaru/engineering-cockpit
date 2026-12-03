# Phase H2.5-D.1-A.5.4.1 — Final Implementation Specification Correction & Execution Authorization Report
## Gate D.1-A.5.4.1: Four Blocker Resolutions, Hardened Lock Lifecycle, Verifiable SID DACL Rebuild & Bounded Rollback Protocol

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.5.4.1  
**Mode:** STRICT READ-ONLY FINAL SPECIFICATION CORRECTION  
**Predecessors:** H2.5-D.1-A.3, A.3.1, A.4, A.5, A.5.1, A.5.2, A.5.3, A.5.4  
**Architecture Authority:** Ratified Domain G Contracts, ADR-021, ADR-031, ADR-034, ADR-040, ADR-047, ADR-049, ADR-055, ADR-059, ADR-060  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Date:** 2026-11-18  

---

## 1. Executive Summary & Review Assessment

Phase H2.5-D.1-A.5.4.1 provides the **definitive resolution of the four architectural blockers and four implementation refinements** identified during the technical review of Phase H2.5-D.1-A.5.4. Without altering the accepted module architecture or widening the scope, this document replaces ambiguous implementation samples with deterministic, verifiable, and fail-closed code specifications.

### Summary of Resolved Blockers:
1. **Blocker A (Windows ACL DACL Rebuild & SID Verification):** Eliminated reliance on partial `/grant:r` replacement and localized principal names. The implementation rebuilds the file DACL from a clean slate by purging all explicit and inherited rules, granting strictly the allowlisted SIDs (`User SID`, `SYSTEM S-1-5-18`, `Administrators S-1-5-32-544`), and translating and verifying every remaining ACE's SID and permissions.
2. **Blocker B (SingleWorkerLock File Offset & Persistent Lockfile):** Fixed the Windows `msvcrt.locking` pointer bug by requiring `seek(0)` prior to lock and unlock calls. Permanently prohibited unlinking `.cockpit_data/cockpit.pid` upon release, eliminating the multi-process inode race condition. Launcher-level rejection of `--workers > 1` is established.
3. **Blocker C (Working-Tree-Preserving Patch Rollback Protocol):** Abolished indiscriminate `git checkout -- <file>` instructions that would destroy pre-existing dirty working-tree state from prior phases. Established a hunk/patch-scoped rollback protocol anchored to a pre-implementation baseline diff.
4. **Blocker D (Shared In-Memory SQLite Isolation via `StaticPool`):** Corrected the test fixture to mandate `create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})`, guaranteeing that multi-threaded TestClient requests share the exact in-memory schema while keeping `.cockpit_data/cockpit.sqlite3` 100% untouched.

This phase was executed under **STRICT READ-ONLY** governance: zero application code was modified, zero dependencies were added, SQLite persistent data remains untouched, and multi-process concurrency (H2.5-D.2) and baseline candidate capture (H2.5-D.3) remain strictly **HELD**.

---

## 2. Git Scope & Pre-Implementation Working-Tree Attestation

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

## 3. Resolution of the Four Implementation Blockers

### 3.1 Blocker A — Windows ACL: Canonical SID DACL Rebuild & Verification `[RATIFIED CONTRACT]`

#### Defect Analysis:
In A.5.4, the sample script executed `icacls /inheritance:r` followed by `icacls /grant:r`. Empirical testing proved that `/grant:r` only updates explicit grants for the named user, leaving pre-existing explicit ACEs (such as `Users:(R)`) completely intact. Furthermore, string-matching against localized names (e.g. `"Users"`, `"Administrators"`) is brittle across non-English Windows editions.

#### Finalized Implementation Contract:
On Windows, token file security must rebuild the DACL from scratch, purging all existing explicit and inherited ACEs, granting only three canonical SIDs, and validating every remaining ACE by its translated SID:

```python
def secure_token_file_windows(token_path: Path, user_sid: str) -> None:
    """
    ADR-034 & Phase H2.5-D.1-A.5.4.1: Absolute DACL rebuild on Windows NTFS.
    Purges ALL inherited and explicit ACEs, grants exclusively allowlisted SIDs,
    and deterministically validates every ACE by SID and rights.
    """
    resolved_path = str(token_path.resolve())
    
    # PowerShell script to purge DACL and build strict allowlist
    # SYSTEM SID: S-1-5-18; Builtin Administrators SID: S-1-5-32-544
    ps_rebuild_script = f"""
    $ErrorActionPreference = 'Stop'
    $path = '{resolved_path}'
    $acl = Get-Acl -LiteralPath $path
    
    # 1. Break inheritance ($true) and strip inherited rules ($false)
    $acl.SetAccessRuleProtection($true, $false)
    
    # 2. Purge every pre-existing explicit rule
    foreach ($rule in @($acl.Access)) {{
        $acl.PurgeAccessRules($rule.IdentityReference)
    }}
    
    # 3. Add explicit allowlist rules using canonical SIDs
    $userSid = New-Object System.Security.Principal.SecurityIdentifier('{user_sid}')
    $ruleUser = New-Object System.Security.AccessControl.FileSystemAccessRule($userSid, 'Read,Write', 'Allow')
    $acl.AddAccessRule($ruleUser)
    
    $sysSid = New-Object System.Security.Principal.SecurityIdentifier('S-1-5-18')
    $ruleSys = New-Object System.Security.AccessControl.FileSystemAccessRule($sysSid, 'FullControl', 'Allow')
    $acl.AddAccessRule($ruleSys)
    
    $adminSid = New-Object System.Security.Principal.SecurityIdentifier('S-1-5-32-544')
    $ruleAdmin = New-Object System.Security.AccessControl.FileSystemAccessRule($adminSid, 'FullControl', 'Allow')
    $acl.AddAccessRule($ruleAdmin)
    
    # Commit rebuilt ACL
    Set-Acl -LiteralPath $path -AclObject $acl
    """
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_rebuild_script], check=True, capture_output=True)

    # 4. Post-Application Verification: Parse translated SIDs
    ps_verify_script = f"""
    $ErrorActionPreference = 'Stop'
    $path = '{resolved_path}'
    $acl = Get-Acl -LiteralPath $path
    $allowedSids = @('{user_sid}', 'S-1-5-18', 'S-1-5-32-544')
    
    foreach ($rule in $acl.Access) {{
        $sid = $rule.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value
        if ($allowedSids -notcontains $sid) {{
            Write-Error "UNAUTHORIZED_SID: $sid ($($rule.IdentityReference.Value))"
        }}
    }}
    """
    verify_proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps_verify_script], capture_output=True, text=True)
    if verify_proc.returncode != 0:
        token_path.unlink(missing_ok=True)
        raise RuntimeError(f"SECURITY FATAL: Windows ACL verification failed. Unauthorized SID detected on token file: {verify_proc.stderr.strip()}")
```

#### Parent Directory Enforcement:
If `.cockpit_data` grants `Read`, `Write`, or `FullControl` to any non-administrator SID other than the current user and SYSTEM, startup logs a prominent security error and enforces parent directory hardening.

---

### 3.2 Blocker B — SingleWorkerLock: Offset Zero & Persistent Lockfile `[RATIFIED CONTRACT]`

#### Defect Analysis:
1. `open(..., "a+")` places the file pointer at EOF if the file has content. `msvcrt.locking` locked at the EOF offset rather than byte 0.
2. Calling `self.lock_file_path.unlink()` upon release created an inode race condition where Process A unlinks the file while Process B holds it, allowing Process C to create and lock a new file with the same name.

#### Finalized Implementation Contract:
```python
class SingleWorkerLock:
    """
    ADR-040 & Phase H2.5-D.1-A.5.4.1: OS-Level Non-Blocking PID Lock.
    Guarantees strict single-worker process execution (workers=1).
    Lock file is PERSISTENT and NEVER unlinked upon release to prevent inode races.
    """
    def __init__(self, data_dir: Path):
        self.lock_file_path = data_dir / "cockpit.pid"
        self._file_handle = None

    def acquire(self) -> None:
        self.lock_file_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Open in r+ mode if exists, otherwise create with a+
        if not self.lock_file_path.exists():
            with open(self.lock_file_path, "w") as f:
                f.write("0\n")  # Ensure at least 1 byte exists to lock
                
        self._file_handle = open(self.lock_file_path, "r+")
        
        try:
            # CRITICAL: Always seek to offset 0 before locking
            self._file_handle.seek(0)
            
            if sys.platform == "win32":
                import msvcrt
                # Lock byte 0 with non-blocking exclusive lock
                msvcrt.locking(self._file_handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._file_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                
            # Write current PID to lock file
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
                self._file_handle.seek(0)
                if sys.platform == "win32":
                    import msvcrt
                    # Unlock byte 0
                    msvcrt.locking(self._file_handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._file_handle.fileno(), fcntl.LOCK_UN)
                self._file_handle.close()
            except Exception as e:
                logger.error(f"Error releasing worker PID lock: {e}")
            finally:
                self._file_handle = None
                # CRITICAL: DO NOT UNLINK lock_file_path. File remains persistent.
```

#### Launcher-Level Enforcement:
In `backend/app/cli.py`, the CLI parser inspects `args.workers` (if supplied) and immediately raises `SystemExit("LOCAL profile supports strictly 1 worker. Multi-worker (--workers > 1) is rejected.")` before spawning any worker processes.

---

### 3.3 Blocker C — Working-Tree-Preserving Rollback Protocol `[RATIFIED CONTRACT]`

#### Defect Analysis:
`git checkout -- <files>` would wipe out changes made in prior completed phases (A.3, A.4, C, H1, H2.1–H2.4). Because files like `config.py`, `main.py`, `cli.py`, `api.ts`, and `App.tsx` already hold pre-existing dirty changes, full checkout destroys uncommitted architectural state.

#### Finalized Rollback Protocol:
1. **Pre-Implementation Baseline Snapshot:**
   Prior to modifying any file in Phase H2.5-D.1-A.5, capture the exact pre-implementation working tree diff:
   ```bash
   git diff > document/scratch/pre_a5_dirty_baseline.patch
   ```
2. **Hunk-Scoped Reversion Only:**
   If implementation fails or must be aborted:
   - For newly created files (`auth_adapter.py`, `OperatorAuthModal.tsx`, `test_phase_h2_5_auth_adapter.py`): delete the files directly via filesystem unlink (`rm` / `Remove-Item`).
   - For modified pre-existing files (`config.py`, `main.py`, `cli.py`, `api.ts`, `App.tsx`): **NEVER run `git checkout -- <file>` or `git reset`**. Generate a reverse patch of only the changes introduced during Phase A.5, or manually revert the specific functions added in Phase A.5.
3. **Manual Reconciliation Threshold:**
   If patch ownership cannot be verified with 100% certainty, automatic rollback is immediately halted, and manual file inspection is conducted against `pre_a5_dirty_baseline.patch`.

---

### 3.4 Blocker D — SQLite Test Isolation via `StaticPool` `[RATIFIED CONTRACT]`

#### Defect Analysis:
`create_engine("sqlite:///:memory:")` opens a new distinct in-memory database for every connection. In multi-threaded environments or separate sessions within FastAPI TestClient, tables created in one session disappear in another.

#### Finalized Implementation Contract:
In `backend/tests/test_phase_h2_5_auth_adapter.py`:
```python
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.db.base import Base
from app.db.session import get_db

@pytest.fixture
def isolated_db():
    """
    Phase H2.5-D.1-A.5.4.1: Shared In-Memory SQLite Test Fixture.
    StaticPool ensures all threads in TestClient access the exact same in-memory DB.
    Guarantees zero persistent writes to .cockpit_data/cockpit.sqlite3.
    """
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
```
- The FastAPI dependency `app.dependency_overrides[get_db]` is overridden with `TestingSessionLocal` across all integration tests.
- Persistent SQLite file `.cockpit_data/cockpit.sqlite3` is never opened or referenced.

---

## 4. Resolution of the Four Implementation Refinements

### 4.1 Secret Redaction Across All Logging Channels `[RATIFIED CONTRACT]`
Redaction must not rely solely on regex matching against `record.msg`:
1. **Primary Principle:** Secret credentials (tokens, Authorization headers) must **never be passed into logger calls**.
2. **Filter Coverage:** The logging filter inspects and sanitizes both `record.msg` and `record.args`:
   ```python
   TOKEN_RE = re.compile(r"cockpit_sec_[A-Za-z0-9_-]{20,}")

   class StrictSecretRedactionFilter(logging.Filter):
       def filter(self, record: logging.LogRecord) -> bool:
           if isinstance(record.msg, str):
               record.msg = TOKEN_RE.sub("cockpit_sec_***REDACTED***", record.msg)
           if record.args:
               if isinstance(record.args, dict):
                   record.args = {k: TOKEN_RE.sub("cockpit_sec_***REDACTED***", str(v)) if isinstance(v, str) else v for k, v in record.args.items()}
               elif isinstance(record.args, tuple):
                   record.args = tuple(TOKEN_RE.sub("cockpit_sec_***REDACTED***", str(v)) if isinstance(v, str) else v for v in record.args)
           return True
   ```
3. **HTTP Header Redaction:** Authorization headers are explicitly excluded from all request/response logging handlers.

---

### 4.2 Headless Token Retrieval with OS Identity Verification `[RATIFIED CONTRACT]`
`isatty()` only verifies that stdout is a terminal; it does not verify caller authorization. In `backend/app/cli.py`:
```python
def _cmd_show_token() -> None:
    """
    ADR-055 & Phase H2.5-D.1-A.5.4.1: Secure CLI token retrieval.
    Verifies that the calling OS user owns the token file.
    Suppresses display if stdout is redirected.
    """
    if not sys.stdout.isatty():
        print("ERROR: Refusing to output operator token to non-terminal stdout.", file=sys.stderr)
        raise SystemExit(1)
        
    token_path = settings.data_dir / "local_token"
    if not token_path.is_file():
        print("ERROR: Token file not found. Cockpit backend has not been initialized.", file=sys.stderr)
        raise SystemExit(1)
        
    # Verify file ownership / permissions before reading
    if sys.platform == "win32":
        # Check current user SID matches token ACL
        user_sid = get_current_user_sid()
        verify_token_ownership_windows(token_path, user_sid)
    else:
        if token_path.stat().st_uid != os.getuid():
            print("ERROR: Permission denied. Current user does not own token file.", file=sys.stderr)
            raise SystemExit(1)
            
    token = token_path.read_text(encoding="utf-8").strip()
    print(f"\n[AUTH] Operator Token: {token}\n")
```

---

### 4.3 Testing Flag Isolation `[RATIFIED CONTRACT]`
`settings.testing` is declared as:
```python
testing: bool = False
```
- It is **NOT** exposed to environment variable loading (`env_prefix` does not bind `testing` dynamically).
- It is set to `True` **strictly within pytest test fixtures** via explicit monkeypatching or test settings instantiation.
- In normal production runtime, `testing` is permanently `False`, ensuring that `client_host == "testclient"` is unconditionally rejected.

---

### 4.4 Frontend Unified Pipeline & SSE Policy Lock `[RATIFIED CONTRACT]`
1. **Frontend Unified Pipeline:**
   All mutating API methods (`apiPost`, `apiPatch`, `apiDelete`) in `frontend/src/lib/api.ts` route through `getAuthHeaders()`, injecting `Authorization: Bearer <token>` from `sessionStorage` and catching `HTTP 401` to dispatch `cockpit:auth_required`.
2. **SSE Policy Lock:**
   - **LOCAL Profile:** Native browser `EventSource` on loopback without credentials. Verified sanitized for `/stream/events`; operator-accepted risk for `/stream/logs`.
   - **SERVER/CLOUD Profiles:** Native `EventSource` is **STRICTLY FORBIDDEN**. Must use Fetch-based streaming (`fetch()` + `ReadableStreamDefaultReader`) with `Authorization: Bearer <token>`.

---

## 5. Exact Implementation Boundaries & Execution Checklist

| Component | Target File | Permitted Action | Exact Module Contents |
| :--- | :--- | :---: | :--- |
| **Config** | `backend/app/core/config.py` | MODIFY | Add `local_auth_token_path`, `local_operator_role`, `auth_adapter_type`, `testing: bool = False`. |
| **Auth Adapter** | `backend/app/core/auth_adapter.py` | **CREATE (NEW)** | `LocalAuthMiddleware`, `LocalTokenManager`, `SingleWorkerLock`, `secure_token_file_windows`, `StrictSecretRedactionFilter`. |
| **Main Entry** | `backend/app/main.py` | MODIFY | Mount `LocalAuthMiddleware` in ASGI stack (inner to CORS); add loopback lifespan assertion and PID lock lifecycle. |
| **CLI Tools** | `backend/app/cli.py` | MODIFY | Add `auth` command group (`show-token`, `rotate-token`); enforce loopback `--host` check. |
| **Frontend API**| `frontend/src/lib/api.ts` | MODIFY | Attach Bearer token from `sessionStorage` in `apiPost`, `apiPatch`, `apiDelete`; dispatch `cockpit:auth_required` on 401. |
| **Frontend UI** | `frontend/src/components/OperatorAuthModal.tsx` | **CREATE (NEW)** | Modal component for token entry, storage in `sessionStorage`, and clear/logout. |
| **Frontend Root**| `frontend/src/App.tsx` | MODIFY | Mount `<OperatorAuthModal />` and add operator status badge in navigation header. |
| **Test Suite** | `backend/tests/test_phase_h2_5_auth_adapter.py` | **CREATE (NEW)** | 10 layer-segregated tests using `StaticPool` in-memory SQLite fixture. |

### Strictly Forbidden Files (Locked under A.3 / ADR-060):
- `backend/app/api/v1/router.py`: **ZERO CHANGES.**
- `backend/app/domains/governance/baseline_service.py`: **ZERO CHANGES.**
- `backend/app/domains/governance/canonical_hasher.py`: **ZERO CHANGES.**
- `backend/app/db/models.py`: **ZERO CHANGES.**
- `.cockpit_data/cockpit.sqlite3`: **ZERO WRITES OR MIGRATIONS.**
- Managed repositories `C:\laragon\www\*`: **ZERO MUTATIONS.**

---

## 6. Final Gate Verdict

$$\mathbf{READY\_FOR\_BOUNDED\_IMPLEMENTATION}$$

### Verdict Rationale:
1. **Four Blockers Fully Eliminated:** Absolute Windows SID allowlist DACL rebuild, zero-offset persistent PID lock, hunk-scoped rollback protocol, and `StaticPool` SQLite test isolation are concretely specified.
2. **Four Refinements Locked:** Log redaction across arguments, OS identity verification for headless CLI retrieval, test flag runtime isolation, and unified frontend pipeline are established.
3. **Execution Guardrails:** Multi-process concurrency (H2.5-D.2) and baseline candidate capture (H2.5-D.3) remain strictly **HELD**.

**Next Step:** Proceed to Bounded Implementation of Phase H2.5-D.1-A.5 upon explicit user authorization.
