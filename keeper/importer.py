"""Plan a batch using public ModDB projects and actual ZIP metadata."""

import json
import re
import secrets
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .files import digest, validate_zip
from .fleet import game_version
from .moddb import CATALOG, MAX_BYTES

BASE = "https://mods.vintagestory.at"
LINK = re.compile(
    r"(?<![\w./-])https?://mods\.vintagestory\.at/(show/mod/\d+|[\w-]+)(?=[/?#\s),;\]>\x22'|]|$)",
    re.I,
)
MAX_FILES = 200
BUILTINS = {"creative", "game", "survival"}


def parse_list(value):
    if not isinstance(value, str) or len(value) > 100000:
        raise ValueError("Paste up to 100,000 characters.")
    links = list(
        dict.fromkeys(
            s.casefold()
            for s in LINK.findall(
                value.replace("\\", " ")
                .replace("https :", "https:")
                .replace("http :", "http:")
            )
        )
    )
    if not 1 <= len(links) <= MAX_FILES:
        raise ValueError(
            f"Paste 1–{MAX_FILES} ModDB page links, including the https:// part."
        )
    return links


def check_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc.lower() not in {
        "mods.vintagestory.at",
        "moddbcdn.vintagestory.at",
    }:
        raise ValueError(
            "Unexpected download host. Only the official ModDB and its CDN are allowed."
        )


class OfficialRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    check_url(url)
    request = Request(
        url,
        headers={
            "User-Agent": "StoryKeeper (+https://github.com/Homie-Hills/StoryKeeper)"
        },
    )
    for attempt in range(3):
        try:
            with build_opener(OfficialRedirects()).open(
                request, timeout=30
            ) as response:
                if int(response.headers.get("Content-Length", 0)) > limit:
                    raise ValueError("Download exceeds size limit.")
                data = response.read(limit + 1)
                if len(data) > limit:
                    raise ValueError("Download exceeds size limit.")
                return data
        except OSError as e:
            if (
                attempt == 2
                or isinstance(e, HTTPError)
                and e.code not in (429, 500, 502, 503, 504)
            ):
                raise
            time.sleep(1 + attempt)


def version_key(raw):
    match = re.fullmatch(
        r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.(\d+))?(?:-([\w.-]+))?(?:\+[\w.-]+)?",
        str(raw).strip(),
        re.I,
    )
    if not match:
        raise ValueError(f"Cannot compare version {raw!r}.")
    *numbers, pre = match.groups()
    return tuple(int(n or 0) for n in numbers) + (
        not pre,
        tuple(
            (0, int(n)) if n.isdigit() else (1, n.lower())
            for n in (pre or "").split(".")
        ),
    )


def satisfies(mid, actual, minimum):
    if not minimum or minimum == "*" or str(actual) == str(minimum):
        return
    if version_key(actual) < version_key(minimum):
        raise ValueError(
            f"{mid} needs at least {minimum}. Found {actual}. Check or update it first."
        )


def select_release(releases, version, mid):
    candidates = []
    target = version_key(version)
    for r in releases:
        if (r.get("modidstr") or "").lower() != mid or not str(
            r.get("filename", "")
        ).lower().endswith(".zip"):
            continue
        for tag in r.get("tags") or []:
            try:
                key = version_key(tag)
            except ValueError:
                continue
            if key[:2] != target[:2] or key > target or (not key[4] and tag != version):
                continue
            stable = "-" not in str(r.get("modversion", ""))
            candidates.append(
                (
                    (
                        tag == version,
                        stable,
                        r.get("created", ""),
                        int(r.get("releaseid", 0)),
                        key,
                    ),
                    r,
                    tag,
                )
            )
    if not candidates:
        raise ValueError(f"No suitable ZIP for Vintage Story {version}.")
    return max(candidates, key=lambda item: item[0])[1:]


def download_release(release, mid):
    url = release.get("mainfile", "")
    if not url.startswith(BASE + "/download/"):
        raise ValueError("Unrecognized ModDB download URL.")
    data = fetch(url, 256 * 1024**2)
    meta = validate_zip(data)
    if meta["id"].lower() != mid or mid in BUILTINS:
        raise ValueError("ZIP ID does not match the selected project.")
    if meta["side"] == "Client":
        raise ValueError("Client-only file.")
    if meta["version"] != release["modversion"] and version_key(
        meta["version"]
    ) != version_key(release["modversion"]):
        raise ValueError(
            f"ZIP version {meta['version']} differs from ModDB {release['modversion']}."
        )
    filename = release["filename"]
    if not re.fullmatch(r"[\w][\w .()+-]{0,160}\.zip", filename, re.I):
        filename = f"{mid}_{release['fileid']}.zip"
    return meta, filename, data


class Catalog:
    def __init__(self, rows):
        self.pages = {}
        self.ids = {}
        for row in rows:
            if (
                row.get("type", "mod") != "mod"
                or type(row.get("assetid")) != int
                or type(row.get("modid")) != int
            ):
                continue
            self.pages[f"show/mod/{row['assetid']}"] = row
            if row.get("urlalias"):
                self.pages[row["urlalias"].lower()] = row
            for mid in row.get("modidstrs") or []:
                key = mid.lower()
                if self.ids.setdefault(key, row) != row:
                    self.ids[key] = None

    def project(self, link):
        row = self.pages.get(link)
        if not row:
            raise ValueError(f"ModDB page not found: {link}")
        ids = row.get("modidstrs") or []
        if len(ids) == 1:
            return ids[0].lower(), row
        # Old releases sometimes have a different ID. Use the chosen release's ID.
        return None, row

    def dependency(self, mid):
        if not self.ids.get(mid):
            raise ValueError(
                f"Missing or ambiguous dependency {mid}. Include its ModDB page explicitly."
            )
        return self.ids[mid]


class Plan:
    def __init__(self, manager, links):
        self.manager = manager
        self.version = game_version(manager.game)
        if not self.version:
            raise ValueError(
                "Cannot detect the game version. Check the game installation in Wrapper settings."
            )
        self.links = links
        self.token = secrets.token_hex(16)
        self.lock = threading.Lock()
        self.temp = tempfile.TemporaryDirectory(prefix="storykeeper-mods-")
        self.status = "checking"
        self.label = "Reading the ModDB catalog…"
        self.items = []
        self.errors = []
        self.total = 0
        self.game = manager.game
        self.current = {m["id"].lower(): m for m in manager.lib.mods() if m["id"]}
        self.files = {}

        self.cancelled = threading.Event()

    def public(self):
        with self.lock:
            return dict(
                token=self.token,
                version=self.version,
                status=self.status,
                label=self.label,
                links=self.links,
                items=list(self.items),
                errors=list(self.errors),
                total=self.total,
            )

    def resolve(self, job):
        mid, row = job
        if self.cancelled.is_set():
            raise ValueError("Import cancelled.")
        if row.get("side") == "client":
            raise ValueError("Client-only project. Leave this out of the server list.")
        if mid and mid in self.current:
            return self.current[mid], None, None
        info = json.loads(fetch(BASE + "/api/mod/" + str(row["modid"]), MAX_BYTES)).get(
            "mod"
        )
        if not info or info.get("assetid") != row["assetid"]:
            raise ValueError("ModDB project mismatch.")
        releases = info.get("releases") or []
        if mid is None:
            choices = []
            for possible in row.get("modidstrs") or []:
                try:
                    r, tag = select_release(releases, self.version, possible.lower())
                except ValueError:
                    continue
                choices.append(
                    (tag == self.version, r.get("created", ""), possible.lower())
                )
            if not choices:
                raise ValueError(f"No suitable release for {self.version}.")
            mid = max(choices)[2]
            if mid in self.current:
                return self.current[mid], None, None
        release, tag = select_release(releases, self.version, mid)
        meta, filename, data = download_release(release, mid)
        sha = digest(data)
        with self.lock:
            self.total += len(data)
            if self.total > 768 * 1024**2:
                raise ValueError("Batch exceeds 768 MiB. Try smaller lists.")
        (Path(self.temp.name) / sha).write_bytes(data)
        return meta, (filename, sha), tag

    def build(self):
        catalog = Catalog(json.loads(fetch(CATALOG, MAX_BYTES))["mods"])
        pending = {}
        for link in self.links:
            try:
                mid, row = catalog.project(link)
                pending[row["assetid"]] = (mid, row)
            except ValueError as exc:
                self.errors.append(str(exc))
        requested = set(pending)
        resolved = {}
        seen = set()
        deps = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            while pending:
                if self.cancelled.is_set():
                    raise ValueError("Cancelled.")
                batch, pending = pending, {}
                seen.update(batch)
                if len(seen) > MAX_FILES:
                    raise ValueError(
                        "Too many projects including dependencies. Split this list."
                    )
                self.label = f"Checking ZIPs and dependencies · {len(seen)} projects"
                futures = {
                    key: pool.submit(self.resolve, job) for key, job in batch.items()
                }
                for key, future in futures.items():
                    row = batch[key][1]
                    try:
                        meta, file, tag = future.result()
                        mid = meta["id"].lower()
                        if mid in resolved:
                            raise ValueError(f"Two projects provide {mid}.")
                        resolved[mid] = meta
                        if file:
                            self.files[mid] = file
                        self.items.append(
                            dict(
                                id=mid,
                                name=meta["name"],
                                version=meta["version"],
                                asset=key,
                                kind="Installed"
                                if not file
                                else "Requested"
                                if key in requested
                                else "Dependency",
                                tag=tag,
                                side=meta["side"],
                            )
                        )
                        reqs = meta.get("requirements")
                        if not isinstance(reqs, dict):
                            raise ValueError("Unsupported dependency metadata.")
                        for dep, minimum in reqs.items():
                            dep = dep.lower()
                            if dep in BUILTINS:
                                satisfies(dep, self.version, minimum)
                            else:
                                deps.append((dep, minimum, mid))
                    except Exception as e:
                        self.errors.append(f"{row.get('name')}: {str(e)[:240]}")
                # Follow requirements of already installed dependencies as well.
                # A local mod may itself be missing part of its dependency tree.
                for dep, _, parent in deps:
                    if dep in resolved:
                        continue
                    try:
                        if dep in self.current:
                            local = self.current[dep]
                            resolved[dep] = local
                            self.items.append(
                                dict(
                                    id=dep,
                                    name=local["name"],
                                    version=local["version"],
                                    asset=None,
                                    kind="Installed",
                                    tag=None,
                                    side=local["side"],
                                )
                            )
                            reqs = local.get("requirements")
                            if not isinstance(reqs, dict):
                                raise ValueError(f"Invalid dependencies in {dep}.")
                            for child, minimum in reqs.items():
                                child = child.lower()
                                if child in BUILTINS:
                                    satisfies(child, self.version, minimum)
                                else:
                                    deps.append((child, minimum, dep))
                            continue
                        row = catalog.dependency(dep)
                        if row["assetid"] not in seen:
                            pending[row["assetid"]] = (dep, row)
                    except ValueError as exc:
                        msg = f"{parent}: {exc}"
                        if msg not in self.errors:
                            self.errors.append(msg)
        for dep, minimum, parent in deps:
            try:
                found = resolved.get(dep) or self.current.get(dep)
                if not found:
                    raise ValueError(f"Required mod {dep} unresolved.")
                satisfies(dep, found["version"], minimum)
            except ValueError as exc:
                self.errors.append(f"{parent}: {exc}")

    def run(self):
        try:
            self.build()
        except Exception as e:
            self.errors.append(str(e)[:300])
        finally:
            with self.lock:
                self.status = (
                    "failed" if self.errors or self.cancelled.is_set() else "ready"
                )
                self.label = (
                    "No changes made" if self.status == "failed" else "Ready for review"
                )
                if self.status == "failed":
                    self.temp.cleanup()

    def discard(self):
        with self.lock:
            self.cancelled.set()
            if self.status != "checking":
                self.temp.cleanup()

    def commit(self, token):
        m = self.manager
        with m.lock:
            m.ensure_idle()
            if not (m.profile / "serverconfig.json").is_file():
                raise ValueError("Profile unavailable.")
            if token != self.token or self.status != "ready" or not self.files:
                raise ValueError("Check the list again.")
            if (
                self.current != {x["id"].lower(): x for x in m.lib.mods() if x["id"]}
                or m.game != self.game
                or game_version(m.game) != self.version
            ):
                raise ValueError(
                    "The game or installed mods changed. Check the list again."
                )

            def files():
                for filename, sha in self.files.values():
                    data = (Path(self.temp.name) / sha).read_bytes()
                    if digest(data) != sha:
                        raise ValueError("Staged ZIP changed.")
                    yield filename, data

            count = m.lib.install(files())
            self.status = "installed"
            self.temp.cleanup()
            m.notice(f"Installed {count} ModDB file(s)")
            return count
