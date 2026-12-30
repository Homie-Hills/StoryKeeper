"""Windows self-update from the public Homie Hills release feed only."""

import hashlib
import io
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .importer import version_key

REPO = "Homie-Hills/StoryKeeper"
FEED = f"https://api.github.com/repos/{REPO}/releases?per_page=100"
ROOT = f"https://github.com/{REPO}/releases/download/"
MAX_PACKAGE = 128 * 1024**2


class GitHubRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme != "https" or parsed.netloc not in {
            "release-assets.githubusercontent.com",
            "objects.githubusercontent.com",
        }:
            raise ValueError("Unexpected GitHub download host.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    req = Request(url, headers={"User-Agent": "Homie-Hills/StoryKeeper"})
    with build_opener(GitHubRedirects()).open(req, timeout=45) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("GitHub response exceeded the size limit.")
    return data


def newest():
    # This repository also publishes preview builds, excluded from /latest.
    releases = json.loads(fetch(FEED, 8 * 1024**2))
    choices = []
    for release in releases:
        tag = release["tag_name"]
        if release.get("draft") or not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
            continue
        version = tag[1:]
        name = f"StoryKeeper-{version}-windows-x64.zip"
        url = ROOT + tag + "/" + name
        for asset in release["assets"]:
            if (
                asset.get("name") == name
                and asset.get("state") == "uploaded"
                and asset.get("browser_download_url") == url
            ):
                choices.append(
                    dict(
                        version=version,
                        preview=bool(release.get("prerelease")),
                        url=url,
                        digest=asset.get("digest"),
                        size=asset["size"],
                    )
                )
    if not choices:
        raise ValueError("No published Windows builds found.")
    return max(choices, key=lambda r: version_key(r["version"]))


def verified_exe(release):
    checksum = release["digest"] or ""
    if not re.fullmatch("sha256:[a-f0-9]{64}", checksum):
        raise ValueError("GitHub did not provide a SHA-256 digest.")
    data = fetch(release["url"], MAX_PACKAGE)
    if (
        len(data) != release["size"]
        or "sha256:" + hashlib.sha256(data).hexdigest() != checksum
    ):
        raise ValueError("GitHub ZIP checksum or size mismatch.")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        name = "StoryKeeper.exe"
        if (
            archive.namelist().count(name) != 1
            or archive.getinfo(name).file_size > MAX_PACKAGE
        ):
            raise ValueError("Invalid Windows release archive.")
        exe = archive.read(name)
        if not exe.startswith(b"MZ"):
            raise ValueError("Invalid Windows executable.")
        return exe


# Keep paths out of script source. PyInstaller's parent can hold the file open
# briefly after the Python process exits, so retry the atomic replacement.
HELPER = r"""
$ErrorActionPreference = 'Stop'
$target = $env:SK_TARGET
$stage = $env:SK_STAGE
$backup = $env:SK_BACKUP
$changed = $false
try {
    $process = Get-Process -Id $env:SK_PID -ErrorAction SilentlyContinue
    if ($process -and !$process.WaitForExit(30000)) { throw 'StoryKeeper is still running.' }
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        $actual = [BitConverter]::ToString($hash.ComputeHash([IO.File]::ReadAllBytes($stage))).Replace('-', '')
        if ($actual -ne $env:SK_SHA) { throw 'Staged file changed.' }
    } finally { $hash.Dispose() }
    for ($i = 0; $i -lt 60; $i++) {
        try {
            [IO.File]::Replace($stage, $target, $backup)
            $changed = $true
            break
        } catch [IO.IOException] { Start-Sleep -Milliseconds 250 }
    }
    if (!$changed) { throw 'The executable is still locked.' }
    $child = Start-Process -FilePath $target -ArgumentList $env:SK_ARGS -WorkingDirectory (Split-Path -LiteralPath $target) -WindowStyle Hidden -PassThru
    if ($child.WaitForExit(6000) -and $child.ExitCode -ne 0) { throw 'The new build exited during startup.' }
} catch {
    $reason = $_.Exception.Message
    if ($changed) { [IO.File]::Replace($backup, $target, $stage) }
    [IO.File]::WriteAllText($env:SK_LOG, $reason)
    if (!(Get-Process -Id $env:SK_PID -ErrorAction SilentlyContinue)) {
        Start-Process -FilePath $target -ArgumentList $env:SK_ARGS -WorkingDirectory (Split-Path -LiteralPath $target) -WindowStyle Hidden
    }
} finally {
    if ([IO.File]::Exists($stage)) { [IO.File]::Delete($stage) }
}
"""


def launch_helper(target, exe, home, args):
    backup = target.with_suffix("." + secrets.token_hex(5) + ".previous.exe")
    with tempfile.NamedTemporaryFile(
        dir=target.parent, prefix=".storykeeper-", delete=False
    ) as tmp:
        stage = Path(tmp.name)
        tmp.write(exe)
    try:
        powershell = (
            Path(os.environ["SystemRoot"])
            / "System32/WindowsPowerShell/v1.0/powershell.exe"
        )
        env = dict(
            os.environ,
            SK_PID=str(os.getpid()),
            SK_TARGET=str(target),
            SK_BACKUP=str(backup),
            SK_STAGE=str(stage),
            SK_LOG=str(home / "update-error.txt"),
            SK_SHA=hashlib.sha256(exe).hexdigest(),
            SK_ARGS=subprocess.list2cmdline(args),
            PYINSTALLER_RESET_ENVIRONMENT="1",
        )
        return subprocess.Popen(
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", HELPER],
            env=env,
            cwd=target.parent,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        stage.unlink(missing_ok=True)
        raise


class WrapperUpdates:
    def __init__(self, fleet, current, port):
        self.fleet, self.port = fleet, port
        self.lock = threading.Lock()
        self.release = None
        self.data = dict(
            current=current,
            status="idle",
            available=False,
            supported=os.name == "nt" and bool(getattr(sys, "frozen", False)),
        )

    def public(self):
        with self.lock:
            return self.data.copy()

    def check(self):
        with self.lock:
            if self.data["status"] in ("checking", "installing"):
                return
            self.data.update(status="checking", available=False, error="")
        threading.Thread(target=self._check, daemon=True).start()

    def _check(self):
        try:
            release = newest()
            with self.lock:
                self.release = release
                self.data.update(
                    status="ready",
                    latest=release["version"],
                    preview=release["preview"],
                    checked=time.time(),
                    available=version_key(release["version"])
                    > version_key(self.data["current"]),
                )
        except Exception as exc:
            with self.lock:
                self.data.update(status="error", available=False, error=str(exc)[:180])

    def install(self, version):
        with self.lock:
            if not self.data["supported"]:
                raise ValueError(
                    "Self-update requires the packaged Windows application."
                )
            if (
                self.data["status"] != "ready"
                or not self.data["available"]
                or version != self.release["version"]
            ):
                raise ValueError("Check for a newer release first.")
            release = self.release
            self.data.update(status="installing")
        try:
            if self.fleet.creating or any(
                s["status"] != "offline" or s["busy"] for s in self.fleet.listing()
            ):
                raise ValueError("Stop all servers and finish active operations first.")
            if newest() != release:
                raise ValueError("The GitHub release changed. Check for updates again.")
            exe = verified_exe(release)
            home = self.fleet.home
            args = ["--home", str(home), "--port", str(self.port)]
            self.fleet.request_exit(
                lambda: launch_helper(Path(sys.executable), exe, home, args)
            )
        except Exception:
            with self.lock:
                self.data["status"] = "ready"
            raise
