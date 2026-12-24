"""Match installed IDs locally against the public Vintage Story ModDB catalog."""

import json
import threading
import time
from http.client import HTTPException
from urllib.request import Request, urlopen

from .files import write_json

CATALOG = "https://mods.vintagestory.at/api/mods"
MAX_BYTES = 32 * 1024**2
MAX_AGE = 24 * 60 * 60


def index_catalog(data):
    """Use the page asset ID. The API's separate numeric modid is not a page ID."""
    if not isinstance(data, dict) or str(data.get("statuscode")) != "200":
        raise ValueError("ModDB catalog unavailable")
    rows = data.get("mods")
    if not isinstance(rows, list):
        raise ValueError("Invalid catalog")
    index = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("type", "mod") != "mod":
            continue
        asset = row.get("assetid")
        ids = row.get("modidstrs")
        if type(asset) is not int or asset <= 0 or not isinstance(ids, list):
            continue
        for mid in ids:
            if not isinstance(mid, str) or not mid:
                continue
            key = mid.casefold()
            if index.setdefault(key, asset) != asset:
                index[key] = None  # Multiple projects claim this ID.
    unique = {key: value for key, value in index.items() if value}
    if not unique:
        raise ValueError("No usable ModDB entries")
    return unique


def fetch_index():
    request = Request(
        CATALOG,
        headers={
            "User-Agent": "StoryKeeper (+https://github.com/Homie-Hills/StoryKeeper)",
            "Accept": "application/json",
        },
    )
    with urlopen(request, timeout=10) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("ModDB catalog exceeds size limit")
    return index_catalog(json.loads(raw))


class ModDB:
    def __init__(self, home):
        self.path = home / "moddb-index.json"
        self.lock = threading.Lock()

    def lookup(self, mods):
        ids = {m["id"].casefold() for m in mods if m.get("id")}
        if not ids:
            return {}, "none"
        with self.lock:
            try:
                cached = json.loads(self.path.read_bytes())
                if (
                    not isinstance(cached, dict)
                    or not cached
                    or not all(
                        type(value) is int and value > 0 for value in cached.values()
                    )
                ):
                    raise ValueError("Invalid cached index")
                age = time.time() - self.path.stat().st_mtime
            except (ValueError, OSError):
                cached, age = {}, MAX_AGE
            status = "current"
            if not 0 <= age < MAX_AGE:
                try:
                    cached = fetch_index()
                except (OSError, HTTPException, ValueError):
                    status = "stale" if cached else "offline"
                else:
                    try:
                        write_json(self.path, cached)
                    except OSError:
                        pass  # Still use this response when storage is read-only.
        return {
            mid: f"https://mods.vintagestory.at/show/mod/{cached[mid]}"
            for mid in ids
            if mid in cached
        }, status
