"""Opt-in per-profile ModDB checks. Only explicit installs download ZIPs."""

import json
import re
import secrets
import shutil
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.request import Request, urlopen

from . import importer as db
from .files import field_path, write_json
from .fleet import game_version
from .server import read

GAME = re.compile(r"\d+\.\d+\.\d+(?:-[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*)?")
STABLE = "https://api.vintagestory.at/stable.json"
slots = threading.BoundedSemaphore(4)


def latest_game():
    req = Request(STABLE, headers={"User-Agent": "Homie-Hills/StoryKeeper"})
    with urlopen(req, timeout=15) as response:
        versions = json.loads(response.read(2 * 1024**2))
    return max(
        (v for v in versions if GAME.fullmatch(v) and "-" not in v),
        key=db.version_key,
    )


def game_target(choice):
    if choice == "latest":
        return latest_game()
    if not isinstance(choice, str) or not GAME.fullmatch(choice):
        raise ValueError("Select Latest or enter a game version such as 1.22.8.")
    return choice


def candidate(mid, installed, target, expected_asset=None):
    current = db.version_key(installed)
    if not re.fullmatch(r"[a-z0-9_-]{1,100}", mid) or mid.isdigit():
        raise ValueError("Cannot identify the project by mod ID.")
    with slots:
        raw = db.fetch(f"{db.BASE}/api/mod/{mid}", db.MAX_BYTES)
    info = json.loads(raw).get("mod") or {}
    asset = info.get("assetid")
    if (
        type(asset) is not int
        or asset < 1
        or info.get("side") == "client"
        or (expected_asset is not None and asset != expected_asset)
    ):
        raise ValueError("Unavailable, changed or client-only project.")
    recognized = False
    matches = []
    for release in info.get("releases") or []:
        tags = release.get("tags")
        if (release.get("modidstr") or "").lower() != mid or not (
            release.get("filename") or ""
        ).lower().endswith(".zip"):
            continue
        try:
            version = db.version_key(release.get("modversion"))
        except ValueError:
            continue
        if version == current:
            recognized = True
        if not isinstance(tags, list) or target not in tags:
            continue
        # Never move a stable installation onto a preview.
        if version > current and (version[4] or not current[4]):
            matches.append((version, release))
    if not recognized:
        raise ValueError(
            "Installed version is absent from this project's release history."
        )
    if not matches:
        return asset, None
    return asset, max(matches, key=lambda item: (item[0], item[1].get("releaseid", 0)))[
        1
    ]


def verify_requirements(updates, mods, target):
    versions = {m["id"].lower(): m["version"] for m in mods if m["id"]}
    versions.update({mid: meta["version"] for mid, meta in updates.items()})
    for mid, meta in updates.items():
        if not isinstance(meta["requirements"], dict):
            raise ValueError(f"Invalid dependencies for {mid}.")
        for dep, minimum in meta["requirements"].items():
            dep = dep.lower()
            if dep in db.BUILTINS:
                db.satisfies(dep, target, minimum)
            elif dep not in versions:
                raise ValueError(f"{mid} needs {dep}. Install that dependency first.")
            else:
                db.satisfies(dep, versions[dep], minimum)


def replace_files(m, originals, files):
    recovery = (
        m.state
        / "previous-mods"
        / (time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(4))
    )
    recovery.mkdir(parents=True)
    moved = []
    try:
        for old in originals:
            path = field_path(m.profile, "Mods/" + old["file"])
            backup = recovery / path.name
            shutil.move(str(path), str(backup))
            moved.append((path, backup))
        m.lib.install(files)
    except Exception:
        for path, backup in reversed(moved):
            if not path.exists():
                shutil.copy2(backup, path)
        raise
    finally:
        m.lib.cache.clear()
    return recovery


class ModUpdates:
    def __init__(self, manager):
        self.m = manager
        self.path = manager.state / "mod-updates.json"
        self.choice = read(self.path, {}).get("target", "")
        self.results = {}
        self.reset()

    def reset(self):
        self.results = {}
        self.data = dict(status="idle", items=[], issues=[], target="", checked=0)

    def public(self):
        with self.m.lock:
            return dict(self.data, choice=self.choice)

    def configure(self, choice):
        with self.m.lock:
            if self.data["status"] in ("checking", "installing"):
                raise ValueError("Wait for the current update operation.")
            if choice not in ("", "latest") and (
                not isinstance(choice, str) or not GAME.fullmatch(choice)
            ):
                raise ValueError("Enter a complete game version such as 1.22.8.")
            write_json(self.path, dict(target=choice))
            self.choice = choice
            self.reset()

    def start(self):
        m = self.m
        with m.lock:
            if self.data["status"] in ("checking", "installing") or m.shutting:
                raise ValueError("Another operation is in progress.")
            self.reset()
            self.data.update(status="checking", token=secrets.token_hex(12))
            threading.Thread(target=self.scan, args=(self.data,), daemon=True).start()

    def scan(self, data):
        m = self.m
        try:
            with m.lock:
                if not (m.profile / "serverconfig.json").is_file():
                    raise ValueError("Server profile unavailable.")
                choice = self.choice or game_version(m.game)
                mods = m.lib.mods()
            target = game_target(choice)
            counts = Counter(mod["id"].lower() for mod in mods)
            issues, results, items = [], {}, []
            with m.lock:
                data.update(target=target, total=len(mods), progress=0)

            def check(mod):
                if m.shutting or data is not self.data:
                    return
                mid = mod["id"].lower()
                if not mid or counts[mid] != 1:
                    raise ValueError("Missing or duplicate ID.")
                return mid, *candidate(mid, mod["version"], target)

            with ThreadPoolExecutor(max_workers=4) as pool:
                jobs = {pool.submit(check, mod): mod for mod in mods}
                for i, job in enumerate(as_completed(jobs), 1):
                    mod = jobs[job]
                    with m.lock:
                        if m.shutting or data is not self.data:
                            for task in jobs:
                                task.cancel()
                            return
                    try:
                        mid, asset, release = job.result()
                        if release:
                            results[mid] = (mod, asset, release)
                            items.append(
                                dict(
                                    id=mid,
                                    name=mod["name"],
                                    old=mod["version"],
                                    new=release["modversion"],
                                    asset=asset,
                                )
                            )
                    except Exception as exc:
                        issues.append(f"{mod['file']} · {str(exc)[:150]}")
                    with m.lock:
                        data["progress"] = i
            with m.lock:
                if data is self.data:
                    items.sort(key=lambda item: item["name"].casefold())
                    self.results = results
                    data.update(
                        status="ready", items=items, issues=issues, checked=time.time()
                    )
                    m.notice(
                        f"ModDB · {len(items)} updates for {target} · {len(issues)} unchecked"
                    )
        except Exception as exc:
            with m.lock:
                data.update(status="error", issues=[str(exc)[:240]])

    def install(self, token, ids):
        m = self.m
        with m.lock:
            m.ensure_idle()
            data = self.data
            if (
                data["status"] != "ready"
                or data["token"] != token
                or not isinstance(ids, list)
                or not ids
                or len(ids) != len(set(ids))
                or any(mid not in self.results for mid in ids)
            ):
                raise ValueError("Check for updates again.")
            target = data["target"]

            def verify_server():
                if (
                    game_version(m.game) != target
                    or not (m.profile / "serverconfig.json").is_file()
                ):
                    raise ValueError(
                        f"This update requires an installed Vintage Story {target} server."
                    )
                mods = m.lib.mods()
                for mid in ids:
                    if [x for x in mods if x["id"].lower() == mid] != [
                        self.results[mid][0]
                    ]:
                        raise ValueError(f"{mid} changed. Check again.")
                return mods

            verify_server()
            data["status"] = "installing"
            m.busy = "Updating mods"
        try:
            if self.choice == "latest" and latest_game() != target:
                raise ValueError("The latest game release changed. Check again.")
            files, updates, total = [], {}, 0
            for mid in ids:
                old, asset, release = self.results[mid]
                _, fresh = candidate(mid, old["version"], target, asset)
                if not fresh or any(
                    fresh.get(k) != release.get(k)
                    for k in (
                        "releaseid",
                        "fileid",
                        "modversion",
                        "mainfile",
                        "filename",
                    )
                ):
                    raise ValueError(f"The release for {mid} changed. Check again.")
                meta, filename, blob = db.download_release(fresh, mid)
                total += len(blob)
                if total > 768 * 1024**2:
                    raise ValueError("Over 768 MiB. Select fewer updates.")
                files.append((filename, blob))
                updates[mid] = meta
            with m.lock:
                m.busy = None
                m.ensure_idle()
                verify_requirements(updates, verify_server(), target)
                backup = replace_files(m, [self.results[mid][0] for mid in ids], files)
                data["items"] = [x for x in data["items"] if x["id"] not in ids]
                for mid in ids:
                    del self.results[mid]
                data["token"] = secrets.token_hex(12)
                m.notice(f"Updated {len(ids)} mod(s) · originals in {backup}")
                return str(backup)
        finally:
            with m.lock:
                if m.busy == "Updating mods":
                    m.busy = None
                data["status"] = "ready"
