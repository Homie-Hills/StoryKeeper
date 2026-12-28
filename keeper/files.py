"""Profile I/O. No mod code is imported or unpacked."""

import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import time
import uuid
import zipfile
from pathlib import Path

import json5

LIMIT = 12 * 1024**2
EXT = {
    ".json",
    ".jsonc",
    ".json5",
    ".cfg",
    ".conf",
    ".ini",
    ".toml",
    ".yml",
    ".yaml",
    ".txt",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".sk-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if path.is_file():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def write_json(path, obj):
    atomic(
        path,
        (
            json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        ).encode(),
    )


def field_path(root, name):
    if (
        not isinstance(name, str)
        or not name
        or "\\" in name
        or ":" in name
        or any(x in ("", ".", "..") or x.endswith((" ", ".")) for x in name.split("/"))
    ):
        raise ValueError("Invalid relative path.")
    path = root / name
    if (
        not path.resolve().is_relative_to(root.resolve())
        or path.resolve() != path.absolute()
    ):
        raise ValueError("Links outside the profile are unsupported.")
    return path


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("Duplicate key " + k)
        result[k] = v
    return result


def parse(text):
    try:
        val = json.loads(text, object_pairs_hook=unique)
        style = "json"
    except json.JSONDecodeError:
        val = json5.loads(text, allow_duplicate_keys=False)
        style = "json5"
    json.dumps(val, allow_nan=False)
    return val, style


def read_limited(path):
    if path.stat().st_size > LIMIT:
        raise ValueError("File exceeds the 12 MiB editor limit.")
    return path.read_bytes()


def entry(z, name, limit=4 * 1024**2):
    item = next((i for i in z.infolist() if i.filename.lower() == name), None)
    if item is None:
        return None
    if item.file_size > limit:
        raise ValueError(name + " too large")
    return z.read(item).decode("utf-8-sig")


def mod_info(source):
    with zipfile.ZipFile(source) as z:
        text = entry(z, "modinfo.json", 512 * 1024)
        if text is None:
            raise ValueError("Missing modinfo.json at the ZIP root.")
        info, _ = parse(text)
        info = {k.lower(): v for k, v in info.items()}
        mid = info.get("modid")
        if not isinstance(mid, str) or not re.fullmatch("[a-zA-Z0-9_-]{1,100}", mid):
            raise ValueError("Invalid mod ID.")
        authors = info.get("authors") or []
        deps = info.get("dependencies") or {}
        return dict(
            id=mid,
            name=str(info.get("name") or mid),
            version=str(info.get("version") or "—"),
            side=str(info.get("side") or "Universal").title(),
            author=", ".join(map(str, authors))
            if isinstance(authors, list)
            else str(authors),
            deps=list(deps) if isinstance(deps, dict) else [],
            requirements=deps if isinstance(deps, dict) else None,
            description=str(info.get("description") or ""),
        )


def validate_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        items = z.infolist()
        if len(items) > 50000 or sum(i.file_size for i in items) > 2 * 1024**3:
            raise ValueError("Archive exceeds the safe size limit.")
        seen = set()
        for i in items:
            path = i.filename.replace("\\", "/").rstrip("/")
            if (
                path.lower() in seen
                or ":" in path
                or any(p in ("", ".", "..") for p in path.split("/"))
                or (i.external_attr >> 16) & 0o170000 == 0o120000
                or i.flag_bits & 1
            ):
                raise ValueError("Unsupported ZIP path, duplicate, link or encryption.")
            seen.add(path.lower())
        if z.testzip():
            raise ValueError("Corrupt ZIP entry.")
    return mod_info(io.BytesIO(data))


class Library:
    def __init__(self, profile, game, state):
        self.profile, self.game, self.state = profile, game, state
        self.cache = {}
        self.schema_key = None

    def mods(self):
        folder = field_path(self.profile, "Mods")
        items = []
        for f in sorted(folder.glob("*"), key=lambda a: a.name.lower()):
            if (
                f.suffix.lower() not in (".zip", ".dll")
                or not f.is_file()
                or f.is_symlink()
            ):
                continue
            stat = f.stat()
            key = (f.name, stat.st_mtime_ns, stat.st_size)
            if key not in self.cache:
                try:
                    if f.suffix.lower() != ".zip":
                        raise ValueError("Loose assembly")
                    meta = mod_info(f)
                except Exception as exc:
                    meta = dict(
                        name=f.stem,
                        id="",
                        author="",
                        side="Unknown",
                        version="—",
                        deps=[],
                        description="",
                        warning=str(exc)[:160],
                    )
                self.cache[key] = dict(
                    **meta, file=f.name, size=stat.st_size, stamp=str(stat.st_mtime_ns)
                )
            items.append(self.cache[key])
        return sorted(items, key=lambda m: m["name"].lower())

    def install(self, files):
        if not files:
            raise ValueError("Select at least one ZIP.")
        folder = field_path(self.profile, "Mods")
        folder.mkdir(exist_ok=True)
        ids = {m["id"].lower() for m in self.mods()}
        names = set()
        batch = []
        for name, data in files:
            if not re.fullmatch(r"[\w][\w .()+-]{0,160}\.zip", name, re.I):
                raise ValueError("Use a simple ZIP filename.")
            path = field_path(folder, name)
            if path.exists() or name.lower() in names:
                raise ValueError(name + " already exists.")
            try:
                meta = validate_zip(data)
            except Exception as exc:
                raise ValueError(name + ": " + str(exc)) from exc
            mid = meta["id"].lower()
            if mid in ids:
                raise ValueError(
                    mid + " is already installed. Remove the old version first."
                )
            ids.add(mid)
            names.add(name.lower())
            batch.append((path, data))
        # Write all contents first. Linking an already complete file will never
        # overwrite an archive another process placed there during validation.
        created = []
        with tempfile.TemporaryDirectory(
            dir=folder.parent, prefix=".install-"
        ) as staging:
            for path, data in batch:
                (Path(staging) / path.name).write_bytes(data)
            try:
                for path, _ in batch:
                    tmp = Path(staging) / path.name
                    if os.name == "nt":
                        tmp.rename(path)
                    else:
                        os.link(tmp, path)
                    created.append(path)
            except Exception:
                for path in created:
                    path.unlink(missing_ok=True)
                raise
        return len(batch)

    def remove(self, name, stamp):
        current = next(
            (m for m in self.mods() if m["file"] == name and m["stamp"] == stamp), None
        )
        if not current:
            raise ValueError("File changed. Reload the manager.")
        src = field_path(self.profile, "Mods/" + name)
        dst = (
            self.state
            / "removed"
            / (time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6] + "-" + name)
        )
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return str(dst)

    def configs(self):
        root = field_path(self.profile, "ModConfig")
        names = ["serverconfig.json"]
        if (self.profile / "servermagicnumbers.json").is_file():
            names.append("servermagicnumbers.json")
        for f in sorted(root.rglob("*"), key=lambda p: str(p).lower()):
            if f.is_file() and f.suffix.lower() in EXT and f.resolve() == f.absolute():
                names.append(f.relative_to(self.profile).as_posix())
        return names

    def config_path(self, name):
        if name not in self.configs():
            raise ValueError("Unknown configuration file.")
        return field_path(self.profile, name)

    def config(self, name):
        data = read_limited(self.config_path(name))
        text = data.decode("utf-8-sig")
        val, style, why = None, "text", ""
        try:
            val, style = parse(text)
        except Exception as exc:
            why = str(exc)[:200]
        return dict(
            name=name,
            rev=digest(data),
            raw=text,
            value=val,
            style=style,
            issue=why,
            schema=self.schema() if name == "serverconfig.json" else {},
        )

    def save(self, name, rev, text):
        path = self.config_path(name)
        old = read_limited(path)
        if digest(old) != rev:
            raise ValueError("This file changed on disk. Reload before saving.")
        if not isinstance(text, str) or len(text.encode()) > LIMIT:
            raise ValueError("Invalid or oversized text.")
        was_json = False
        if old.decode("utf-8-sig").lstrip().startswith(("{", "[")):
            try:
                parse(old.decode("utf-8-sig"))
                was_json = True
            except ValueError:
                pass
        if path.suffix.lower().startswith(".json") or was_json:
            val, style = parse(text)
            if name == "serverconfig.json" and (
                not isinstance(val, dict)
                or not isinstance(val.get("WorldConfig"), dict)
            ):
                raise ValueError("Keep a server configuration object with WorldConfig.")
            if path.suffix.lower() == ".json" and style != "json":
                try:
                    json.loads(old.decode("utf-8-sig"))
                except ValueError:
                    pass
                else:
                    raise ValueError("Use strict JSON for this file.")
        history = (
            self.state
            / "revisions"
            / (time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6])
            / name
        )
        atomic(history, old)
        atomic(
            path,
            text.encode("utf-8-sig" if old.startswith(b"\xef\xbb\xbf") else "utf-8"),
        )
        return str(history)

    def schema(self):
        mods = self.mods()
        key = [(m["file"], m["stamp"]) for m in mods]
        if self.schema_key == key:
            return self.schema_cache
        result = {}

        def add(attrs):
            for attr in attrs:
                if isinstance(attr, dict) and isinstance(attr.get("code"), str):
                    result[attr["code"]] = {
                        k: attr[k]
                        for k in (
                            "category",
                            "values",
                            "names",
                            "dataType",
                            "default",
                            "min",
                            "max",
                            "step",
                            "onlyDuringWorldCreate",
                        )
                        if k in attr
                    }

        for directory in [self.game / "Mods", self.profile / "Mods"]:
            dll = directory / "VSSurvivalMod.dll"
            if dll.is_file():
                try:
                    raw = dll.read_bytes()
                    offset = raw.index(b'"worldConfigAttributes"')
                    data = (
                        raw[offset:]
                        .split(b":", 1)[1]
                        .lstrip()
                        .decode("utf8", "replace")
                    )
                    add(json.JSONDecoder().raw_decode(data)[0])
                except (ValueError, IndexError):
                    pass
                break
        for mod in mods:
            if mod["file"].lower().endswith(".zip"):
                try:
                    with zipfile.ZipFile(self.profile / "Mods" / mod["file"]) as z:
                        text = entry(z, "worldconfig.json")
                        if text:
                            add(parse(text)[0]["worldConfigAttributes"])
                except Exception:
                    continue
        self.schema_cache = result
        self.schema_key = key
        return result
