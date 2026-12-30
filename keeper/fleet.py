"""Isolated Vintage Story installations and persistent, independently running servers."""

import ipaddress
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
from pathlib import Path

from .files import write_json
from .server import Manager, launch_command, read


def game_version(game):
    versions = [
        f.stem[8:]
        for f in (game / "assets").glob("version-*.txt")
        if re.fullmatch(r"version-\d+\.\d+\.\d+[\w.-]*", f.stem)
    ]
    if len(versions) == 1:
        return versions[0]
    try:
        deps = read(game / "VintagestoryServer.deps.json", {})
    except (OSError, ValueError):
        return ""
    for target in deps.get("targets", {}).values():
        for name in target:
            match = re.fullmatch(r"VSEssentials.Reference/(\d+\.\d+\.\d+)\.0", name)
            if match:
                return match[1]
    return ""


def directory(value):
    value = os.path.expandvars(value.strip().strip('"'))
    if not value or not Path(value).expanduser().is_absolute():
        raise ValueError("Enter a full folder path.")
    return Path(value).expanduser().resolve()


def game_path(value):
    game = directory(value)
    return game.parent if game.is_file() else game


def local_only(address):
    address = str(address or "").strip().lower()
    if address.rstrip(".") == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(address.strip("[]"))
    except ValueError:
        return False
    return (getattr(ip, "ipv4_mapped", None) or ip).is_loopback


def free_port(port):
    try:
        with socket.socket() as tcp, socket.socket(type=socket.SOCK_DGRAM) as udp:
            for sock in (tcp, udp):
                sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False


def create_files(source, target, name, port):
    """Build in a private sibling directory. Publish only after --genconfig succeeds."""
    if not name or len(name) > 100 or not name.isprintable():
        raise ValueError("Give the server a name of 1–100 characters.")
    if target.is_relative_to(source) or source.is_relative_to(target):
        raise ValueError("Keep the new server outside the source installation.")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError("Choose an empty or new destination folder.")
    launch_command(source, target)
    if (
        not (source / "assets/game").is_dir()
        or not (source / "Mods/VSEssentials.dll").is_file()
    ):
        raise ValueError(
            "Select the complete Vintage Story installation with assets and built-in Mods."
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    profile, game = target / "Profile", target / "Server"
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".storykeeper-") as tmp:
        root = Path(tmp) / "server"
        runtime = root / "Server"
        data = root / "Profile"
        (runtime / "Mods").mkdir(parents=True)
        for folder in ("assets", "Lib"):
            shutil.copytree(source / folder, runtime / folder)
        for f in source.iterdir():
            if f.is_file() and (
                f.suffix.lower() in (".dll", ".pdb")
                and not f.name.startswith("ModMaker")
                or f.name.startswith("VintagestoryServer")
                or f.name == "credits.txt"
            ):
                shutil.copy2(f, runtime / f.name)
        for mod in ("VSEssentials", "VSSurvivalMod", "VSCreativeMod"):
            shutil.copy2(source / "Mods" / (mod + ".dll"), runtime / "Mods")
        result = subprocess.run(
            launch_command(runtime, data) + ["--genconfig"],
            cwd=runtime,
            capture_output=True,
            timeout=90,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        cfg = read(data / "serverconfig.json", {})
        if result.returncode or not cfg.get("WorldConfig"):
            raise ValueError(
                "Vintage Story could not generate serverconfig.json. Check the game install and .NET runtime."
            )
        cfg.update(
            ServerName=name,
            Ip="127.0.0.1",
            Port=port,
            VerifyPlayerAuth=True,
            AdvertiseServer=False,
            Upnp=False,
            ModPaths=["Mods", str(profile / "Mods")],
        )
        cfg["WorldConfig"].update(
            WorldName=name, SaveFileLocation=str(profile / "Saves/default.vcdbs")
        )
        write_json(data / "serverconfig.json", cfg)
        (data / "ModConfig").mkdir(exist_ok=True)
        if target.exists():
            # Only an empty folder can be removed. Preserve existing contents on races.
            target.rmdir()
        root.rename(target)
    return profile, game


class Fleet:
    def __init__(self, first):
        self.home = first.home
        self.done = threading.Event()
        self.lock = threading.RLock()
        self.launch_lock = threading.Lock()
        self.active = {}
        self.members = {}
        self.running = False
        self.creating = False
        self.default = first.state.name
        self._add(first)
        cfg = read(self.home / "setup.json", {})
        for entry in cfg.get("servers", []):
            path = Path(entry["profile"]).resolve()
            if not any(m.profile == path for m in self.members.values()):
                self._add(Manager(self.home, path, Path(entry["game"])))
        self.legacy_target = next(
            (
                k
                for k, m in self.members.items()
                if str(m.profile) == cfg.get("profile")
            ),
            self.default,
        )

    def _add(self, m):
        from .updates import ModUpdates

        m.updates = ModUpdates(m)
        m.fleet = self
        self.members[m.state.name] = m
        if self.running:
            threading.Thread(target=m.loop, daemon=True).start()

    def reserve(self, m, port, save):
        with self.launch_lock:
            for owner, (other, path) in self.active.items():
                if owner is m:
                    continue
                if other == port:
                    raise ValueError(
                        f"Port {port} is already assigned to a running server."
                    )
                if path == save:
                    raise ValueError("Another running server uses this save file.")
            self.active[m] = (port, save)

    def release(self, m):
        with self.launch_lock:
            self.active.pop(m, None)

    def get(self, key=None):
        with self.lock:
            m = self.members.get(key or self.default)
            if m is None:
                raise ValueError(
                    "Unknown server. Reopen StoryKeeper to refresh the list."
                )
            return m

    def listing(self):
        result = []
        with self.lock:
            for key, m in self.members.items():
                if m.profile == self.home / "unconfigured":
                    continue
                try:
                    cfg = read(m.profile / "serverconfig.json", {})
                    port = int(cfg.get("Port", 42420))
                    name = cfg.get("ServerName") or m.profile.name
                except (OSError, ValueError, TypeError, AttributeError):
                    cfg, port, name = {}, 0, m.profile.name
                result.append(
                    dict(
                        id=key,
                        name=name,
                        profile=str(m.profile),
                        game=str(m.game),
                        port=port,
                        ip=cfg.get("Ip") or "All interfaces",
                        localOnly=local_only(cfg.get("Ip")),
                        upnp=cfg.get("Upnp") is True,
                        updates=len(m.updates.data["items"]),
                        status=m.status,
                        busy=m.busy,
                        available=bool(cfg),
                        version=game_version(m.game) if cfg else "",
                    )
                )
        return result

    def next_port(self):
        used = {s["port"] for s in self.listing()}
        return next(
            (n for n in range(42420, 65536) if n not in used and free_port(n)), 0
        )

    def save(self, **extra):
        with self.lock:
            cfg = read(self.home / "setup.json", {})
            m = self.get()
            startup = cfg.get("startup", {})
            if startup.get("auto") and "targets" not in startup:
                startup["targets"] = [self.legacy_target]
            cfg.update(
                profile=str(m.profile),
                game=str(m.game),
                servers=[
                    dict(profile=str(i.profile), game=str(i.game))
                    for i in self.members.values()
                    if i.profile != self.home / "unconfigured"
                ],
            )
            cfg.update(extra)
            write_json(self.home / "setup.json", cfg)

    def connect(self, profile, game):
        with self.lock:
            if self.done.is_set() or any(m.shutting for m in self.members.values()):
                raise ValueError("StoryKeeper is closing.")
            if (profile / "Profile/serverconfig.json").is_file() and not (
                profile / "serverconfig.json"
            ).is_file():
                profile = (profile / "Profile").resolve()
            if not (profile / "serverconfig.json").is_file() or not isinstance(
                read(profile / "serverconfig.json", {}), dict
            ):
                raise ValueError(
                    "Choose a server profile with serverconfig.json or its parent folder."
                )
            launch_command(game, profile)
            m = next(
                (item for item in self.members.values() if item.profile == profile),
                None,
            )
            if m is None:
                m = Manager(self.home, profile, game)
                self._add(m)
            elif game != m.game:
                with m.lock:
                    m.ensure_idle()
                    m.activate(profile, game)
                    m.updates.reset()
            self.default = m.state.name
            self.save()
            return self.default

    def create(self, body):
        target = directory(body["destination"])
        game = game_path(body["game"])
        port = int(body["port"])
        with self.lock:
            if self.done.is_set() or any(m.shutting for m in self.members.values()):
                raise ValueError("StoryKeeper is closing.")
            if self.creating:
                raise ValueError("Another installation is in progress.")
            if (
                not 1 <= port <= 65535
                or any(s["port"] == port for s in self.listing())
                or not free_port(port)
            ):
                raise ValueError(
                    "Choose a free, unique TCP and UDP port between 1 and 65535."
                )
            if any(
                target.is_relative_to(path)
                for m in self.members.values()
                for path in (m.profile, m.game, self.home)
            ):
                raise ValueError(
                    "Use a folder outside existing servers and StoryKeeper storage."
                )
            self.creating = True
        try:
            return self.connect(*create_files(game, target, body["name"].strip(), port))
        finally:
            with self.lock:
                self.creating = False

    def forget(self, key):
        with self.lock:
            if key not in self.members:
                raise ValueError("Unknown server.")
            m = self.get(key)
            with m.lock:
                m.ensure_idle()
                if any(j.get("enabled") for j in m.jobs):
                    raise ValueError("Disable this server’s schedules first.")
                if key in self.targets():
                    raise ValueError("Clear this server from Windows startup first.")
                if getattr(m, "plan", None):
                    m.plan.discard()
                m.done.set()
                m.shutting = True
                del self.members[key]
            if not self.members:
                self._add(Manager(self.home, self.home / "unconfigured", m.game))
            if key == self.default:
                self.default = next(
                    (
                        k
                        for k, i in self.members.items()
                        if i.profile != self.home / "unconfigured"
                    ),
                    next(iter(self.members)),
                )
            self.save()
            return self.default

    def targets(self):
        cfg = read(self.home / "setup.json", {}).get("startup", {})
        return cfg.get("targets", [self.legacy_target]) if cfg.get("auto") else []

    def run(self, auto):
        self.running = True
        for m in self.members.values():
            threading.Thread(target=m.loop, daemon=True).start()
            if m.updates.choice:
                m.updates.start()
        if auto:
            for key in self.targets() or [self.default]:
                if key not in self.members:
                    self.get().notice(
                        "An automatic start target is unavailable. Review startup settings."
                    )
                    continue
                m = self.get(key)
                try:
                    m.action("start")
                except Exception as exc:
                    m.notice("Automatic start failed · " + str(exc))

    def request_exit(self, before_exit=None):
        with self.lock:
            from contextlib import ExitStack

            with ExitStack() as locks:
                for m in self.members.values():
                    locks.enter_context(m.lock)
                if self.creating or any(
                    m.proc or m.busy or m.shutting or m.status != "offline"
                    for m in self.members.values()
                ):
                    raise ValueError(
                        "Stop all servers and finish active operations before exiting."
                    )
                if before_exit:
                    before_exit()
                for m in self.members.values():
                    m.shutting = True
                threading.Timer(0.5, self.done.set).start()

    def shutdown(self):
        for m in self.members.values():
            m.shutting = True
        for m in self.members.values():
            if getattr(m, "plan", None):
                m.plan.discard()
            m.shutdown()
