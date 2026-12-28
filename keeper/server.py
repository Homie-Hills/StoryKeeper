import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
import zipfile
from collections import deque
from datetime import datetime
from pathlib import Path

import psutil

from .files import Library, digest, write_json
from .scheduler import new_job, next_run


def launch_command(game, profile):
    exe = game / ("VintagestoryServer.exe" if os.name == "nt" else "VintagestoryServer")
    dll = game / "VintagestoryServer.dll"
    if exe.is_file() and os.access(exe, os.X_OK):
        args = [str(exe)]
    elif dll.is_file() and shutil.which("dotnet"):
        args = [shutil.which("dotnet"), str(dll)]
    else:
        raise ValueError(
            "Choose the game folder containing the Vintage Story server executable in Setup."
        )
    return args + ["--dataPath", str(profile)]


def read(path, default):
    return (
        json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else default
    )


class Manager:
    def __init__(self, home, profile, game):
        self.home = home
        self.fleet = None
        self.lock = threading.RLock()
        self.logs = deque(maxlen=1800)
        self.sequence = 0
        self.status = "offline"
        self.proc = None
        self.activity = deque(maxlen=40)
        self.busy = None
        self.started = 0
        self.cpu = None
        self.lastsave = None
        self.shutting = False
        self.done = threading.Event()
        self.activate(profile, game)

    def activate(self, profile, game):
        state = self.home / "instances" / digest(str(profile).encode())[:16]
        state.mkdir(parents=True, exist_ok=True)
        jobs = read(state / "schedules.json", [])
        self.profile, self.game, self.state = profile, game, state
        self.lib = Library(profile, game, state)
        self.jobs = jobs
        self.activity.clear()
        self.logs.clear()
        self.lastsave = None
        self.notice("Profile selected · " + profile.name)

    def output(self, line):
        self.sequence += 1
        self.logs.append(dict(id=self.sequence, text=line[:4096], ts=time.time()))

    def notice(self, msg):
        self.activity.appendleft(dict(text=msg, ts=time.time()))
        self.output("[StoryKeeper] " + msg)

    def ensure_idle(self):
        if self.shutting:
            raise ValueError("Server disconnected or wrapper closing.")
        if self.status != "offline" or self.busy:
            raise ValueError(
                "Stop the server and wait for active operations to finish first."
            )
        # Avoid a second launch or disk edits if another wrapper owns this profile.
        for other in psutil.process_iter(["name"]):
            try:
                if (other.info["name"] or "").lower() not in {
                    "vintagestoryserver",
                    "vintagestoryserver.exe",
                    "dotnet",
                    "dotnet.exe",
                }:
                    continue
                args = other.cmdline() or []
                if not any(
                    Path(x).name.lower()
                    in (
                        "vintagestoryserver.exe",
                        "vintagestoryserver",
                        "vintagestoryserver.dll",
                    )
                    for x in args[:3]
                ):
                    continue
                for i, a in enumerate(args):
                    if a.lower().split("=")[0] != "--datapath":
                        continue
                    val = a.split("=", 1)[1] if "=" in a else args[i + 1]
                    if (Path(other.cwd()) / val).resolve() == self.profile:
                        raise ValueError(
                            "An external server is using this profile. Stop it first."
                        )
            except (psutil.Error, OSError, IndexError):
                continue

    def start(self):
        self.ensure_idle()
        if not (self.profile / "serverconfig.json").is_file():
            raise ValueError("Choose an existing server data folder in Setup.")
        cfg = read(self.profile / "serverconfig.json", {})
        port = int(cfg.get("Port", 42420))
        try:
            if any(
                c.status == "LISTEN" and c.laddr.port == port
                for c in psutil.net_connections("tcp")
            ):
                raise ValueError("Server port %s already has a listener." % port)
        except psutil.AccessDenied:
            pass
        args = launch_command(self.game, self.profile)
        if self.fleet:
            save = (
                cfg.get("WorldConfig", {}).get("SaveFileLocation")
                or "Saves/default.vcdbs"
            )
            self.fleet.reserve(self, port, (self.profile / save).resolve())
        try:
            return self._launch(args)
        except Exception:
            if self.fleet and not self.proc:
                self.fleet.release(self)
            raise

    def _launch(self, args):
        p = subprocess.Popen(
            args,
            cwd=self.game,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf8",
            errors="replace",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            start_new_session=os.name != "nt",
        )
        self.proc = p
        self.started = time.time()
        self.status = "starting"
        self.cpu = psutil.Process(p.pid)
        self.cpu.cpu_percent()
        self.notice("Starting server")
        threading.Thread(target=self.monitor, args=(p,), daemon=True).start()
        return "Starting server"

    def monitor(self, p):
        for raw in p.stdout:
            line = raw.rstrip()
            with self.lock:
                self.output(line)
                if (
                    "Dedicated Server now running" in line
                    and "[Server Event]" in line
                    and self.status == "starting"
                ):
                    self.status = "online"
                    self.notice("Server ready")
                if re.search(
                    r"\[Server (Notification|Event)\] (World saved!|Autosave completed)",
                    line,
                ):
                    self.lastsave = time.time()
                if self.busy == "World backup" and re.search(
                    r"\[Server (Notification|Event)\] Backup complete!", line
                ):
                    self.busy = None
                    self.notice("World backup complete")
                if self.busy == "World backup" and re.search(
                    r"\[Server (Error|Warning)\].*backup", line, re.I
                ):
                    self.busy = None
                    self.notice("Backup warning · inspect console")
        code = p.wait()
        with self.lock:
            again = self.status == "restarting" and code == 0 and not self.shutting
            self.status = "offline"
            self.proc = self.cpu = None
            if self.fleet:
                self.fleet.release(self)
            self.busy = None
            self.notice(f"Server exited · code {code}")
            if again:
                try:
                    self.start()
                except Exception as e:
                    self.notice("Restart failed · " + str(e))

    def send(self, cmd):
        if not self.proc or self.proc.poll() is not None:
            raise ValueError("Server is offline.")
        cmd = cmd.strip()
        if not cmd or any(c in cmd for c in "\r\n\x00") or len(cmd) > 4096:
            raise ValueError("Enter one console command per line.")
        self.proc.stdin.write(cmd + "\n")
        self.proc.stdin.flush()

    def action(self, action, command=""):
        with self.lock:
            if action == "start":
                return self.start()
            if action == "backup":
                return self.backup()
            if action in ("stop", "restart"):
                if self.busy:
                    raise ValueError("Wait for the backup to finish.")
                if self.status not in ("starting", "online"):
                    raise ValueError("Server is not running or already stopping.")
                self.send("/stop")
                self.status = "restarting" if action == "restart" else "stopping"
                message = "Graceful " + action + " requested"
            elif self.status != "online":
                raise ValueError("The server must be online.")
            elif action == "save":
                if self.busy:
                    raise ValueError("Backup in progress.")
                self.send("/autosavenow")
                message = "Save requested"
            elif action == "command":
                if self.busy:
                    raise ValueError("Backup in progress.")
                commands = [c.strip() for c in command.splitlines() if c.strip()]
                if not commands or len(commands) > 20:
                    raise ValueError("Use 1–20 game commands.")
                for cmd in commands:
                    if cmd.lower().lstrip("/").split(" ")[0] in (
                        "stop",
                        "hardstop",
                        "genbackup",
                    ):
                        raise ValueError(
                            "Use the server controls for stops and backups."
                        )
                for cmd in commands:
                    self.send(cmd if cmd.startswith("/") else "/" + cmd)
                message = f"Sent {len(commands)} console command(s)"
            else:
                raise ValueError("Unknown action.")
            self.notice(message)
            return message

    def backup(self):
        if not (self.profile / "serverconfig.json").is_file():
            raise ValueError("Connect a server profile first.")
        if self.busy:
            raise ValueError("A backup is already in progress.")
        tag = (
            "StoryKeeper-"
            + datetime.now().strftime("%Y%m%d-%H%M%S")
            + "-"
            + uuid.uuid4().hex[:5]
        )
        if self.status == "online":
            self.send("/genbackup " + tag + ".vcdbs")
            self.busy = "World backup"
            self.notice("World backup requested")
            return self.busy
        self.ensure_idle()
        self.busy = "Profile backup"
        self.notice("Building profile backup")
        threading.Thread(target=self.snapshot, args=(tag,), daemon=True).start()
        return self.busy

    def snapshot(self, tag):
        tmp = self.state / (tag + ".partial")

        def fail(error):
            raise error

        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
                for folder, dirs, files in os.walk(self.profile, onerror=fail):
                    root = Path(folder)
                    if root == self.profile:
                        dirs[:] = [
                            d
                            for d in dirs
                            if d.lower()
                            not in (
                                "backups",
                                "backupsaves",
                                "cache",
                                "logs",
                                ".storykeeper",
                            )
                        ]
                    dirs[:] = [
                        d
                        for d in dirs
                        if (root / d).resolve() == root / d and (root / d) != self.home
                    ]
                    for file in files:
                        path = root / file
                        if path.is_file() and path.resolve() == path:
                            z.write(
                                path,
                                path.relative_to(self.profile).as_posix(),
                                zipfile.ZIP_STORED
                                if path.suffix.lower() in (".zip", ".bin")
                                else zipfile.ZIP_DEFLATED,
                            )
            with zipfile.ZipFile(tmp) as check:
                if check.testzip():
                    raise ValueError("Archive integrity check failed.")
            folder = self.state / "backups"
            folder.mkdir(exist_ok=True)
            tmp.replace(folder / (tag + ".zip"))
            message = "Profile backup verified"
        except Exception as e:
            message = "Backup failed · " + str(e)
            tmp.unlink(missing_ok=True)
        finally:
            with self.lock:
                self.busy = None
                self.notice(message)

    def backups(self):
        result = []
        for label, root in [
            ("profile", self.state / "backups"),
            ("world", self.profile / "Backups"),
            ("old", self.profile / "BackupSaves"),
        ]:
            if root.resolve() != root:
                continue
            for path in root.glob("*"):
                if (
                    path.is_file()
                    and path.resolve() == path
                    and path.suffix.lower() in (".vcdbs", ".zip", ".bak")
                ):
                    st = path.stat()
                    result.append(
                        dict(
                            name=path.name,
                            type=label,
                            size=st.st_size,
                            ts=st.st_mtime,
                            path=str(path),
                        )
                    )
        return sorted(result, key=lambda r: r["ts"], reverse=True)

    def persist(self):
        write_json(self.state / "schedules.json", self.jobs)

    def job(self, data):
        with self.lock:
            old = next((j for j in self.jobs if j["id"] == data.get("id")), None)
            if data.get("id") and not old:
                raise ValueError("Unknown schedule.")
            if data.get("remove"):
                if not old:
                    raise ValueError("Unknown schedule.")
                self.jobs.remove(old)
            else:
                item = new_job(data)
                if old:
                    self.jobs[self.jobs.index(old)] = item
                else:
                    self.jobs.append(item)
            self.persist()

    def tick(self, now):
        with self.lock:
            if self.shutting:
                return
            for j in self.jobs:
                if not j["enabled"] or j["next"] > now:
                    continue
                late = now - j["next"] > 90
                if j["repeat"] == "once":
                    j["enabled"] = False
                else:
                    j["next"] = next_run(j, now)
                j["last"] = now
                j["result"] = "Dispatching"
                self.persist()
                try:
                    j["result"] = (
                        "Skipped · missed window"
                        if late
                        else self.action(j["action"], j["command"])
                    )
                except Exception as exc:
                    j["result"] = "Skipped · " + str(exc)
                self.notice(j["name"] + " · " + j["result"])
                self.persist()

    def loop(self):
        while not self.done.wait(1):
            try:
                self.tick(time.time())
            except Exception as error:
                with self.lock:
                    self.notice("Scheduler error · " + str(error))
                self.done.wait(30)

    def shutdown(self):
        self.shutting = True
        self.done.set()
        while self.busy == "Profile backup":
            time.sleep(0.2)
        with self.lock:
            if self.proc and self.status in ("starting", "online"):
                self.send("/stop")
            child = self.proc
        if child:
            child.wait()

    def summary(self, after):
        with self.lock:
            cfg = {}
            try:
                cfg = (
                    read(self.profile / "serverconfig.json", {}) if self.profile else {}
                )
            except Exception:
                pass
            mem = cpu = 0
            if self.cpu:
                try:
                    mem = self.cpu.memory_info().rss
                    cpu = round(self.cpu.cpu_percent() / (psutil.cpu_count() or 1), 1)
                except psutil.Error:
                    pass
            return dict(
                status=self.status,
                busy=self.busy,
                uptime=int(time.time() - self.started) if self.proc else 0,
                cpu=cpu,
                memory=mem,
                ram=psutil.virtual_memory().total,
                pid=self.proc.pid if self.proc else None,
                name=cfg.get("ServerName") or "Vintage Story",
                world=cfg.get("WorldConfig", {}).get("WorldName") or "New world",
                port=cfg.get("Port", 42420),
                ip=cfg.get("Ip") or "All interfaces",
                capacity=cfg.get("MaxClients"),
                configured=bool(cfg),
                lastsave=self.lastsave,
                events=list(self.activity)[:14],
                logs=[line for line in self.logs if line["id"] > after][-500:],
                seq=self.sequence,
                jobs=self.jobs,
                backups=self.backups(),
                hosttime=datetime.now().astimezone().strftime("%a %H:%M %Z"),
                windows=os.name == "nt",
                profile=str(self.profile),
                game=str(self.game),
                storage=str(self.state),
                startup=read(self.home / "setup.json", {}).get("startup", {}),
            )
