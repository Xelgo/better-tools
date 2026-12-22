"""Identify the 1C build serving a local cluster port, without opening an infobase."""

import os
import re
import subprocess
from pathlib import Path

import reader_processes

# A machine can have multiple installations, stopped services and multiple clusters.
# Match the listening manager to its parent service before reading the executable version.
LOCAL_BUILD = r"""
$ErrorActionPreference = 'Stop'
$pattern = '^\s*TCP\s+(?:0\.0\.0\.0|127\.0\.0\.1|\[::1?\]):PORT_NUMBER\s+(?:0\.0\.0\.0|\[::\]):0\s+\S+\s+(\d+)\s*$'
$listeners = @(& "$env:SystemRoot\System32\netstat.exe" -ano |
    ForEach-Object { if ($_ -match $pattern) { $Matches[1] } } | Select-Object -Unique)
if ($listeners.Count -ne 1) { exit 1 }
$manager = Get-CimInstance Win32_Process -Filter "ProcessId=$($listeners[0]) AND Name='rmngr.exe'"
if (!$manager) { exit 1 }
$service = @(Get-CimInstance Win32_Service -Filter "ProcessId=$($manager.ParentProcessId) AND State='Running'")
if ($service.Count -ne 1 -or $service[0].PathName -notmatch '^\s*"?([A-Za-z]:\\[^"]*\\ragent\.exe)"?(?:\s|$)') { exit 1 }
$bin = [IO.Path]::GetDirectoryName($Matches[1])
$exe = [IO.Path]::Combine($bin, 'rmngr.exe')
if ($manager.ExecutablePath -and $manager.ExecutablePath -ne $exe) { exit 1 }
[Diagnostics.FileVersionInfo]::GetVersionInfo($exe).ProductVersion
"""


def local_version(server):
    if not isinstance(server, str):
        return ""
    match = re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::([0-9]{1,5}))?", server, re.IGNORECASE)
    if os.name != "nt" or not match:
        return ""
    port = int(match[1] or "1541")
    if not 1 <= port <= 65535:
        return ""
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = reader_processes.run_batch(
            [shell, "-NoProfile", "-NonInteractive", "-Command", LOCAL_BUILD.replace("PORT_NUMBER", str(port))],
            capture_output=True, timeout=6,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    build = result.stdout.strip()
    if result.returncode or not re.fullmatch(rb"\d+\.\d+\.\d+\.\d+", build):
        return ""
    return build.decode("ascii")
