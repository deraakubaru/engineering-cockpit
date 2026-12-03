"""
Trusted ASGI Authentication Adapter Architecture & Runtime Enforcement (ADR-060 / Phase H2.5-D.1-A.5).

Provides:
1. SingleWorkerLock: OS-level non-blocking PID mutex guaranteeing single-process concurrency.
2. LocalTokenManager: Cryptographically secure token lifecycle, Windows ACL / POSIX permission enforcement,
   strict parent directory verification, and fail-closed failure handling.
3. StrictSecretRedactionFilter: Zero-leakage secret filter scrubbing tokens from logging subsystems.
4. LocalAuthMiddleware: Fail-closed ASGI middleware enforcing loopback origin, CORS compatibility,
   read-only loopback viewer access, and mutative operator Bearer token authentication.
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import stat
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, BinaryIO, Set

from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import settings
from app.api.v1.permissions import ROLE_PERMISSIONS_CATALOG, RESTRICTED_ROLES

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class SecurityVerificationError(RuntimeError):
    """Raised when ACL, ownership, or security boundary verification fails."""
    pass


class SingleWorkerLockError(RuntimeError):
    """Raised when the single-worker process lock cannot be acquired."""
    pass


# ---------------------------------------------------------------------------
# 1. SingleWorkerLock: OS-Level Single-Process Lock (Never Unlinked)
# ---------------------------------------------------------------------------

class SingleWorkerLock:
    """
    Guarantees that only a single Cockpit backend process runs against the local workspace state.
    Uses binary file locking (msvcrt on Windows, fcntl on POSIX) on byte 0.
    The lockfile is never deleted/unlinked on release to avoid creation/locking races.
    """

    def __init__(self, lock_path: Path):
        self.lock_path = lock_path
        self._file_handle: BinaryIO | None = None
        self._is_locked: bool = False

    def acquire(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        # Open in binary read/write mode, create if missing
        fd = os.open(str(self.lock_path), os.O_RDWR | os.O_CREAT, 0o600)
        handle = os.fdopen(fd, "r+b")
        try:
            # Ensure at least 1 byte exists in file before attempting lock
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0\n")
                handle.flush()
            handle.seek(0)

            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

            # Record PID into lockfile
            handle.seek(0)
            handle.write(f"{os.getpid()}\n".encode("ascii"))
            handle.truncate()
            handle.flush()

            self._file_handle = handle
            self._is_locked = True
            return True
        except (OSError, IOError):
            try:
                handle.close()
            except Exception:
                pass
            return False
        except Exception:
            try:
                handle.close()
            except Exception:
                pass
            raise

    def release(self) -> None:
        if self._is_locked and self._file_handle:
            try:
                self._file_handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(self._file_handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._file_handle.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
            finally:
                try:
                    self._file_handle.close()
                except Exception:
                    pass
                self._file_handle = None
                self._is_locked = False
                # Architectural invariant: NEVER unlink self.lock_path to preserve lock sequence integrity.


# ---------------------------------------------------------------------------
# 2. Secret Redaction Filter
# ---------------------------------------------------------------------------

class StrictSecretRedactionFilter(logging.Filter):
    """
    Intercepts log records to scrub authentication tokens and credentials.
    Scrubs record.msg and record.args (supporting tuples, lists, and dicts).
    """
    _registered_secrets: Set[str] = set()

    @classmethod
    def register_secret(cls, secret: str) -> None:
        if secret and len(secret) >= 16:
            cls._registered_secrets.add(secret)

    def _redact_text(self, text: str) -> str:
        if not text:
            return text
        result = text
        for s in self._registered_secrets:
            if s in result:
                result = result.replace(s, "[REDACTED_LOCAL_TOKEN]")
        # Regex pattern for generic Bearer token headers
        result = re.sub(r"(Bearer\s+)[A-Za-z0-9_-]{20,}", r"\1[REDACTED_TOKEN]", result)
        return result

    def _redact_obj(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self._redact_text(obj)
        elif isinstance(obj, tuple):
            return tuple(self._redact_obj(x) for x in obj)
        elif isinstance(obj, list):
            return [self._redact_obj(x) for x in obj]
        elif isinstance(obj, dict):
            return {k: self._redact_obj(v) for k, v in obj.items()}
        return obj

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._redact_text(record.msg)
        if record.args:
            record.args = self._redact_obj(record.args)
        return True


def install_secret_redaction_filter(token: str | None = None) -> None:
    """Installs the redaction filter on root and application loggers."""
    if token:
        StrictSecretRedactionFilter.register_secret(token)
    redaction_filter = StrictSecretRedactionFilter()
    root_logger = logging.getLogger()
    if redaction_filter not in root_logger.filters:
        root_logger.addFilter(redaction_filter)
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error", "fastapi"):
        l = logging.getLogger(name)
        if redaction_filter not in l.filters:
            l.addFilter(redaction_filter)


# ---------------------------------------------------------------------------
# 3. Windows ACL & POSIX Permission Enforcement
# ---------------------------------------------------------------------------

WINDOWS_SYSTEM_SID = "S-1-5-18"
WINDOWS_ADMIN_SID = "S-1-5-32-544"
WINDOWS_BROAD_SIDS = {"S-1-1-0", "S-1-5-11", "S-1-5-32-545"}  # Everyone, Authenticated Users, Users


def rebuild_windows_token_acl(token_path: Path) -> None:
    """
    Rebuilds DACL on Windows:
    - Breaks inheritance ($true, $false).
    - Sets Owner to Current User.
    - Grants SYSTEM (S-1-5-18) FullControl.
    - Grants Administrators (S-1-5-32-544) FullControl.
    - Grants Current User Read, Write, Synchronize.
    Paths are passed via environment variables (safe argument passing).
    """
    resolved = str(token_path.resolve())
    ps_script = """
    $ErrorActionPreference = 'Stop'
    $targetPath = $env:TARGET_PATH
    $currUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $item = Get-Item -LiteralPath $targetPath
    $acl = $item.GetAccessControl([System.Security.AccessControl.AccessControlSections]::Access)
    $acl.SetAccessRuleProtection($true, $false)

    # Purge existing rules to build clean allowlist DACL
    foreach ($rule in @($acl.Access)) {
        $acl.PurgeAccessRules($rule.IdentityReference)
    }

    $systemSid = New-Object System.Security.Principal.SecurityIdentifier('S-1-5-18')
    $adminSid = New-Object System.Security.Principal.SecurityIdentifier('S-1-5-32-544')

    $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($systemSid, [System.Security.AccessControl.FileSystemRights]::FullControl, [System.Security.AccessControl.AccessControlType]::Allow)))
    $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($adminSid, [System.Security.AccessControl.FileSystemRights]::FullControl, [System.Security.AccessControl.AccessControlType]::Allow)))
    $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($currUser, [System.Security.AccessControl.FileSystemRights]'Read, Write, Synchronize', [System.Security.AccessControl.AccessControlType]::Allow)))

    $item.SetAccessControl($acl)
    """
    env = os.environ.copy()
    env["TARGET_PATH"] = resolved
    res = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", "-"],
        input=ps_script,
        env=env,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise SecurityVerificationError(f"Failed to rebuild Windows ACL on token file: {res.stderr.strip()}")


def verify_windows_token_and_parent_acl(token_path: Path) -> None:
    """
    Deterministically verifies Windows DACL on both token file and its parent directory.
    Fails closed if unexpected SIDs, Deny ACEs, or unauthorized broad write permissions exist.
    """
    resolved_file = str(token_path.resolve())
    resolved_parent = str(token_path.resolve().parent)

    inspect_script = """
    $ErrorActionPreference = 'Stop'
    $filePath = $env:TARGET_FILE
    $parentPath = $env:TARGET_PARENT

    $currUserSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value

    # 1. File Inspection
    $fileAcl = Get-Acl -LiteralPath $filePath
    $fileOwnerSid = $fileAcl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value
    $fileRules = @()
    foreach ($r in $fileAcl.Access) {
        $sidVal = $r.IdentityReference.Value
        try {
            $sidVal = ($r.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier])).Value
        } catch {}
        $fileRules += @{
            Sid = $sidVal
            Rights = $r.FileSystemRights.ToString()
            Type = $r.AccessControlType.ToString()
            IsInherited = $r.IsInherited
        }
    }

    # 2. Parent Inspection
    $parentAcl = Get-Acl -LiteralPath $parentPath
    $parentOwnerSid = $parentAcl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value
    $parentRules = @()
    foreach ($pr in $parentAcl.Access) {
        $psidVal = $pr.IdentityReference.Value
        try {
            $psidVal = ($pr.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier])).Value
        } catch {}
        $parentRules += @{
            Sid = $psidVal
            Rights = $pr.FileSystemRights.ToString()
            Type = $pr.AccessControlType.ToString()
            IsInherited = $pr.IsInherited
        }
    }

    $data = @{
        CurrentUserSid = $currUserSid
        FileOwnerSid = $fileOwnerSid
        FileProtected = $fileAcl.AreAccessRulesProtected
        FileRules = $fileRules
        ParentOwnerSid = $parentOwnerSid
        ParentRules = $parentRules
    }

    $data | ConvertTo-Json -Depth 5
    """

    env = os.environ.copy()
    env["TARGET_FILE"] = resolved_file
    env["TARGET_PARENT"] = resolved_parent
    res = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", "-"],
        input=inspect_script,
        env=env,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise SecurityVerificationError(f"PowerShell ACL inspection failed: {res.stderr.strip()}")

    try:
        data = json.loads(res.stdout)
    except Exception as exc:
        raise SecurityVerificationError(f"Failed to parse ACL verification output: {exc}")

    curr_user_sid = data.get("CurrentUserSid")
    allowed_file_sids = {curr_user_sid, WINDOWS_SYSTEM_SID, WINDOWS_ADMIN_SID}

    # A. Verify Token File Ownership
    file_owner = data.get("FileOwnerSid")
    if file_owner not in (curr_user_sid, WINDOWS_ADMIN_SID):
        raise SecurityVerificationError(
            f"Token file owner '{file_owner}' does not match current user ({curr_user_sid}) or Administrators."
        )

    # B. Verify Token File Inheritance is Blocked
    if not data.get("FileProtected"):
        raise SecurityVerificationError("Token file DACL has active inheritance. Inheritance must be disabled.")

    # C. Verify Token File ACEs
    file_rules = data.get("FileRules", [])
    if not isinstance(file_rules, list):
        file_rules = [file_rules]

    for rule in file_rules:
        sid = rule.get("Sid")
        ace_type = rule.get("Type")
        is_inherited = rule.get("IsInherited")
        rights = rule.get("Rights", "")

        if ace_type != "Allow":
            raise SecurityVerificationError(f"Disallowed ACE type '{ace_type}' on token file.")
        if is_inherited:
            raise SecurityVerificationError("Inherited ACE detected on protected token file.")
        if sid not in allowed_file_sids:
            raise SecurityVerificationError(f"Unauthorized SID '{sid}' granted access to token file.")
        if sid == curr_user_sid and ("Read" not in rights or "Write" not in rights):
            raise SecurityVerificationError(f"Current user ACE lacks required Read/Write permissions: {rights}")

    # D. Verify Parent Directory Ownership & Broad Permissions
    parent_owner = data.get("ParentOwnerSid")
    if parent_owner not in (curr_user_sid, WINDOWS_ADMIN_SID):
        raise SecurityVerificationError(
            f"Parent directory owner '{parent_owner}' does not match current user or Administrators."
        )

    parent_rules = data.get("ParentRules", [])
    if not isinstance(parent_rules, list):
        parent_rules = [parent_rules]

    dangerous_rights = {"Write", "Modify", "FullControl", "CreateFiles"}
    for pr in parent_rules:
        psid = pr.get("Sid")
        ptype = pr.get("Type")
        prights = pr.get("Rights", "")
        if psid in WINDOWS_BROAD_SIDS and ptype == "Allow":
            for d in dangerous_rights:
                if d in prights:
                    raise SecurityVerificationError(
                        f"Parent directory grants dangerous permission '{d}' to broad group '{psid}'."
                    )


def rebuild_posix_token_acl(token_path: Path) -> None:
    """POSIX: strict 0o600 file permissions."""
    os.chmod(str(token_path), 0o600)


def verify_posix_token_and_parent_acl(token_path: Path) -> None:
    """POSIX: verify file mode 0o600 and parent directory isolation."""
    st = token_path.stat()
    if stat.S_IMODE(st.st_mode) != 0o600:
        raise SecurityVerificationError(
            f"Token file permissions are {oct(stat.S_IMODE(st.st_mode))}, expected 0o600."
        )
    if st.st_uid != os.getuid():
        raise SecurityVerificationError(
            f"Token file owned by UID {st.st_uid}, expected current UID {os.getuid()}."
        )

    parent_st = token_path.parent.stat()
    if parent_st.st_mode & 0o022 != 0:
        raise SecurityVerificationError(
            f"Parent directory has group/world writable permissions: {oct(stat.S_IMODE(parent_st.st_mode))}."
        )
    if parent_st.st_uid != os.getuid():
        raise SecurityVerificationError(
            f"Parent directory owned by UID {parent_st.st_uid}, expected current UID {os.getuid()}."
        )


def enforce_and_verify_token_acl(token_path: Path, rebuild_if_needed: bool = True) -> None:
    """Dispatches ACL enforcement and verification per OS platform."""
    if os.name == "nt":
        if rebuild_if_needed:
            rebuild_windows_token_acl(token_path)
        verify_windows_token_and_parent_acl(token_path)
    else:
        if rebuild_if_needed:
            rebuild_posix_token_acl(token_path)
        verify_posix_token_and_parent_acl(token_path)


# ---------------------------------------------------------------------------
# 4. LocalTokenManager: Token Lifecycle & Retrieval
# ---------------------------------------------------------------------------

class LocalTokenManager:
    """
    Manages the lifecycle of the local operator authentication token.
    Fails closed on any security or permission anomaly. Preserves failure evidence.
    Synchronizes access across threads and validates token file metadata on disk
    to detect token rotation or file modification immediately without server restart.
    """

    def __init__(self, token_path: Path | None = None):
        self.token_path = token_path or settings.local_auth_token_path
        self._cached_token: str | None = None
        self._cached_mtime_ns: int | None = None
        self._cached_size: int | None = None
        self._cached_file_id: tuple[int, int] | None = None
        self._lock = threading.Lock()

    def _read_and_cache_token_locked(self) -> str:
        if not self.token_path.exists():
            self._cached_token = None
            self._cached_mtime_ns = None
            self._cached_size = None
            self._cached_file_id = None
            raise SecurityVerificationError(
                f"Local token file at {self.token_path} does not exist. Fail-closed."
            )

        try:
            st = self.token_path.stat()
        except OSError as exc:
            self._cached_token = None
            self._cached_mtime_ns = None
            self._cached_size = None
            self._cached_file_id = None
            raise SecurityVerificationError(f"Failed to stat token file: {exc}")

        file_id = (st.st_dev, st.st_ino)
        if (
            self._cached_token is not None
            and st.st_mtime_ns == self._cached_mtime_ns
            and st.st_size == self._cached_size
            and file_id == self._cached_file_id
        ):
            return self._cached_token

        # Metadata changed or uninitialized -> invalidate cache and re-verify
        self._cached_token = None
        self._cached_mtime_ns = None
        self._cached_size = None
        self._cached_file_id = None

        enforce_and_verify_token_acl(self.token_path, rebuild_if_needed=False)
        token = self.token_path.read_text(encoding="utf-8").strip()
        if len(token) < 32:
            raise SecurityVerificationError(
                f"Local token at {self.token_path} is invalid or corrupted (length < 32). "
                "Controlled operator intervention required."
            )
        self._cached_token = token
        self._cached_mtime_ns = st.st_mtime_ns
        self._cached_size = st.st_size
        self._cached_file_id = file_id
        install_secret_redaction_filter(token)
        return token

    def get_token(self) -> str:
        """Retrieves and validates existing token on disk. Fails closed if missing, unreadable, or invalid."""
        with self._lock:
            return self._read_and_cache_token_locked()

    def get_or_create_token(self, create_if_missing: bool = True) -> str:
        with self._lock:
            if self.token_path.exists():
                return self._read_and_cache_token_locked()

            if not create_if_missing:
                self._cached_token = None
                self._cached_mtime_ns = None
                self._cached_size = None
                self._cached_file_id = None
                raise SecurityVerificationError(
                    f"Local token file at {self.token_path} does not exist. Fail-closed."
                )

            # Generate fresh 32-byte (256-bit) cryptographically secure URL-safe token
            fresh_token = secrets.token_urlsafe(32)
            self.token_path.parent.mkdir(parents=True, exist_ok=True)
            self.token_path.write_text(fresh_token, encoding="utf-8")

            # Hardening and verification
            enforce_and_verify_token_acl(self.token_path, rebuild_if_needed=True)
            st = self.token_path.stat()
            self._cached_token = fresh_token
            self._cached_mtime_ns = st.st_mtime_ns
            self._cached_size = st.st_size
            self._cached_file_id = (st.st_dev, st.st_ino)
            install_secret_redaction_filter(fresh_token)
            return fresh_token

    def rotate_token(self) -> str:
        with self._lock:
            fresh_token = secrets.token_urlsafe(32)
            self.token_path.parent.mkdir(parents=True, exist_ok=True)
            self.token_path.write_text(fresh_token, encoding="utf-8")
            enforce_and_verify_token_acl(self.token_path, rebuild_if_needed=True)
            st = self.token_path.stat()
            self._cached_token = fresh_token
            self._cached_mtime_ns = st.st_mtime_ns
            self._cached_size = st.st_size
            self._cached_file_id = (st.st_dev, st.st_ino)
            install_secret_redaction_filter(fresh_token)
            return fresh_token


# Global singleton instance
local_token_manager = LocalTokenManager()


# ---------------------------------------------------------------------------
# 5. LocalAuthMiddleware: ASGI Authentication Adapter
# ---------------------------------------------------------------------------

_MUTATIVE_BASELINE_PATTERN = re.compile(
    r"^(?:/api/v1)?/workspaces/[^/]+/harness/(?:baseline/(?:candidate|promote|deactivate|legacy/decommission/(?:challenge|confirm))|snapshot)/?$"
)
_MUTATIVE_CONFIG_PATTERN = re.compile(
    r"^(?:/api/v1)?/resources/[^/]+/configs(?:/[^/]+/rollback)?/?$"
)


_ALLOWED_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "::1"})

# The only tokenless POST allowed: read-only candidate validation (SEC-H25-09).
_READONLY_POST_PATTERN = re.compile(
    r"^(?:/api/v1)?/workspaces/[^/]+/harness/baseline/validate/?$"
)


class LocalAuthMiddleware:
    """
    ASGI Pure Middleware enforcing defense-in-depth:
    1. Loopback origin validation.
    2. OPTIONS preflight pass-through for CORS.
    3. Public health endpoints bypass.
    4. Mutative endpoint authentication requirement (Bearer token).
    5. Read-only loopback viewer access fallback.
    """

    def __init__(self, app: ASGIApp, token_manager: LocalTokenManager | None = None):
        self.app = app
        self.token_manager = token_manager or local_token_manager

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)

        # 1. Peer host extraction and loopback gate
        client = scope.get("client")
        client_host = client[0] if client else None
        is_loopback = False

        if client_host:
            try:
                ip = ipaddress.ip_address(client_host)
                is_loopback = ip.is_loopback
            except ValueError:
                if client_host in ("localhost", "127.0.0.1", "::1", "testclient"):
                    is_loopback = True
        elif settings.testing:
            is_loopback = True

        # DNS-rebinding guard: a page on evil.example that rebinds to 127.0.0.1 still
        # sends its own hostname in Host, so only loopback hostnames are accepted.
        # Non-loopback peers fall through to the explicit loopback rejection below.
        if (
            scope["type"] in ("http", "websocket")
            and is_loopback
            and not self._is_allowed_host(scope, client_host)
        ):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 4403, "reason": "Host not allowed"})
            else:
                await self._send_json(send, 403, "Access forbidden: Host header is not a loopback address.")
            return

        if scope["type"] == "websocket":
            if not is_loopback:
                # Close WebSocket with 4403 (Policy Violation)
                await send({"type": "websocket.close", "code": 4403, "reason": "Non-loopback forbidden"})
                return
            return await self.app(scope, receive, send)

        if scope["type"] == "http":
            if not is_loopback:
                await self._send_json(send, 403, "Access forbidden: Non-loopback request rejected in LOCAL profile.")
                return

            method = scope.get("method", "GET").upper()
            path = scope.get("path", "")

            # CORS OPTIONS preflight pass-through (handled by CORSMiddleware)
            if method == "OPTIONS":
                return await self.app(scope, receive, send)

            # Public unauthenticated endpoints
            if path in ("/health", "/docs", "/openapi.json", "/redoc"):
                scope.setdefault("state", {})["user"] = None
                return await self.app(scope, receive, send)

            # Extract Authorization header
            headers = dict(scope.get("headers", []))
            auth_header_val = headers.get(b"authorization", b"").decode("latin-1").strip()

            if auth_header_val.startswith("Bearer "):
                candidate_token = auth_header_val[7:].strip()
                try:
                    expected_token = self.token_manager.get_token()
                except Exception as exc:
                    logger.error("Authentication adapter failure during token retrieval: %s", exc)
                    await self._send_json(send, 500, "Internal authentication adapter failure.")
                    return

                if hmac.compare_digest(candidate_token.encode("utf-8"), expected_token.encode("utf-8")):
                    # Authenticated Operator Principal (SEC-H25-08)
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
                else:
                    await self._send_json(send, 401, "Invalid or expired local authentication token.")
                    return

            # Check for FastAPI dependency overrides in testing
            from app.api.v1.permissions import get_current_user
            from app.main import app as main_app
            if main_app.dependency_overrides.get(get_current_user):
                override_fn = main_app.dependency_overrides[get_current_user]
                scope.setdefault("state", {})["user"] = override_fn()
                return await self.app(scope, receive, send)

            # No Bearer token provided
            if method in ("GET", "HEAD"):
                # Loopback Read-Only Viewer Principal
                viewer_role = "viewer"
                perms = sorted(list(ROLE_PERMISSIONS_CATALOG.get(viewer_role, set())))
                scope.setdefault("state", {})["user"] = {
                    "sub": "local-viewer",
                    "username": "local-viewer",
                    "role": viewer_role,
                    "roles": [viewer_role],
                    "permissions": perms,
                    "auth_type": "LOCAL_LOOPBACK_READONLY",
                    "is_operator": False,
                }
                return await self.app(scope, receive, send)
            else:
                # Mutative methods (POST, PUT, PATCH, DELETE) without Bearer token (SEC-H25-09)
                if method == "POST" and _READONLY_POST_PATTERN.match(path):
                    # POST-shaped but read-only by contract (SEC-H25-09): viewer may call it.
                    scope.setdefault("state", {})["user"] = None
                    return await self.app(scope, receive, send)
                if _MUTATIVE_BASELINE_PATTERN.match(path):
                    await self._send_json(
                        send,
                        401,
                        "Authentication required: mutative baseline operations require a valid local operator Bearer token.",
                    )
                    return
                if _MUTATIVE_CONFIG_PATTERN.match(path):
                    await self._send_json(
                        send,
                        401,
                        "Authentication required: mutative configuration operations require a valid local operator Bearer token.",
                    )
                    return
                # Deny by default: every other mutation (runtime start/stop, actions, backups,
                # workspaces, MCP calls...) also requires the operator token, so a local
                # process or cross-site form POST cannot drive the API anonymously.
                await self._send_json(
                    send,
                    401,
                    "Authentication required: mutative operations require a valid local operator Bearer token.",
                )
                return

        return await self.app(scope, receive, send)

    @staticmethod
    def _is_allowed_host(scope: Scope, client_host: str | None) -> bool:
        headers = dict(scope.get("headers", []))
        host_val = headers.get(b"host", b"").decode("latin-1").strip().lower()
        if not host_val:
            return False
        if host_val.startswith("["):
            hostname = host_val[1:].split("]", 1)[0]
        else:
            hostname = host_val.rsplit(":", 1)[0] if host_val.count(":") == 1 else host_val
        if hostname in _ALLOWED_HOSTNAMES:
            return True
        # Starlette's in-process TestClient uses Host 'testserver' with peer 'testclient';
        # real sockets always carry an IP peer, so this cannot be reached over the network.
        return hostname == "testserver" and client_host == "testclient"

    async def _send_json(self, send: Send, status: int, detail: str) -> None:
        body = json.dumps({"detail": detail}).encode("utf-8")
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        })
        await send({
            "type": "http.response.body",
            "body": body,
            "more_body": False,
        })
