"""Native Windows folder dialog, opened on this machine (Cockpit is local and loopback-only)."""
from __future__ import annotations

import base64
import subprocess

from app.domains.repos.provisioning import ProvisioningError

_SCRIPT = r"""
Add-Type -AssemblyName System.Windows.Forms
$owner = New-Object System.Windows.Forms.Form
$owner.TopMost = $true
$owner.StartPosition = 'CenterScreen'
$owner.ShowInTaskbar = $true
$owner.Show()
$owner.Activate()
$d = New-Object System.Windows.Forms.FolderBrowserDialog
$d.Description = 'Choose a repo folder'
$d.ShowNewFolderButton = $false
$r = $d.ShowDialog($owner)
$owner.Close()
if ($r -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($d.SelectedPath) }
"""

PICK_TIMEOUT_SEC = 300


def pick_folder() -> str | None:
    """Return the chosen folder, or None if the operator cancelled."""
    encoded = base64.b64encode(_SCRIPT.encode("utf-16-le")).decode("ascii")
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=PICK_TIMEOUT_SEC,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProvisioningError(f"The folder dialog could not be opened: {exc}")
    if proc.returncode != 0:
        raise ProvisioningError(f"The folder dialog failed: {(proc.stderr or '').strip()[-400:]}")
    return proc.stdout.strip() or None
