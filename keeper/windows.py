"""Windows task registration. Runs only on an explicit user action."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
$ErrorActionPreference='Stop'
$name=$env:SK_NAME
$user=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$task=Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction SilentlyContinue
if ($env:SK_MODE -eq 'off') {
    if ($task) { Unregister-ScheduledTask -TaskName $name -TaskPath '\' -Confirm:$false }
    exit 0
}
if ($env:SK_MODE -eq 'boot') {
    $trigger=New-ScheduledTaskTrigger -AtStartup
    $trigger.Delay='PT45S'
    $principal=New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Limited
} else {
    $trigger=New-ScheduledTaskTrigger -AtLogOn -User $user
    $principal=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
}
$action=New-ScheduledTaskAction -Execute $env:SK_BIN -Argument $env:SK_ARGS -WorkingDirectory $env:SK_DIR
$settings=New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $name -TaskPath '\' -Action $action -Settings $settings -Principal $principal -Trigger $trigger -Description 'Homie Hills StoryKeeper local server wrapper' -Force | Out-Null
"""


def task_spec(home, mode, auto):
    if mode not in ("boot", "login", "off"):
        raise ValueError("Unknown startup mode.")
    frozen = getattr(sys, "frozen", False)
    exe = Path(sys.executable)
    if not frozen and exe.with_name("pythonw.exe").exists():
        exe = exe.with_name("pythonw.exe")
    args = [] if frozen else [str(Path(__file__).resolve().parent.parent / "app.py")]
    args += ["--home", str(home), "--background"]
    if auto:
        args.append("--start")
    return dict(
        SK_NAME="StoryKeeper-"
        + hashlib.sha256(str(home).lower().encode()).hexdigest()[:10],
        SK_MODE=mode,
        SK_BIN=str(exe),
        SK_ARGS=subprocess.list2cmdline(args),
        SK_DIR=str(exe.parent),
    )


def register(home, mode, auto):
    if os.name != "nt":
        raise ValueError("Task Scheduler requires Windows.")
    env = task_spec(home, mode, auto)
    ps = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    result = subprocess.run(
        [str(ps), "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
        env={**os.environ, **env},
        capture_output=True,
        timeout=40,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode:
        details = result.stderr.decode(errors="replace").splitlines()
        raise ValueError(
            "Task Scheduler refused the change. Boot registration may require running StoryKeeper once as administrator. "
            + (details[0][:230] if details else "")
        )
    return env["SK_NAME"]
