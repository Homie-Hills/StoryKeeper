"""Offline integration checks with isolated profiles and synthetic ModDB responses."""

import io
import json
import subprocess
import time
import zipfile
from unittest.mock import Mock

import pytest

import app
from keeper import importer
from keeper.files import write_json
from keeper.fleet import Fleet, create_files
from keeper.server import Manager


def make_manager(root, name, port):
    game = root / "game"
    (game / "assets/game").mkdir(parents=True, exist_ok=True)
    (game / "assets/version-1.22.8.txt").touch()
    (game / "VintagestoryServer.exe").touch()
    (game / "VintagestoryServer").touch(mode=0o755)
    (game / "Mods").mkdir(exist_ok=True)
    for built in ["VSEssentials", "VSCreativeMod", "VSSurvivalMod"]:
        (game / "Mods" / (built + ".dll")).touch()
    (game / "Lib").mkdir(exist_ok=True)
    profile = root / name
    write_json(
        profile / "serverconfig.json", dict(ServerName=name, Port=port, WorldConfig={})
    )
    return Manager(root / "keeper", profile, game)


@pytest.fixture
def first(tmp_path):
    return make_manager(tmp_path, "Valley", 42420)


@pytest.mark.parametrize(
    "address,local",
    [("127.0.0.1", True), ("::1", True), ("localhost", True), (None, False), ("192.168.1.9", False)],
)
def test_network_hints_follow_profile(first, address, local):
    fleet = Fleet(first)
    assert fleet.listing()[0]["port"] == 42420
    write_json(first.profile / "serverconfig.json", dict(Ip=address, Port=44001, Upnp=True))
    server = fleet.listing()[0]
    assert server["port"] == 44001 and server["localOnly"] is local
    assert server["ip"] == (address or "All interfaces")
    assert server["upnp"] is True


def test_create_runtime_and_isolation(first, tmp_path, monkeypatch):
    target = tmp_path / "New server"
    (first.game / "Mods/personal.zip").touch()
    (first.game / "Vintagestory.exe").touch()

    def generate(cmd, **kwargs):
        assert cmd[-1] == "--genconfig"
        assert cmd[-3] == "--dataPath"
        from pathlib import Path

        write_json(
            Path(cmd[-2]) / "serverconfig.json",
            dict(WorldConfig=dict(PlayStyle="surviveandbuild")),
        )
        return Mock(returncode=0)

    monkeypatch.setattr(subprocess, "run", generate)
    profile, runtime = create_files(first.game, target, "Alpine", 42621)
    cfg = json.loads((profile / "serverconfig.json").read_bytes())
    assert cfg["Port"] == 42621 and cfg["Ip"] == "127.0.0.1"
    assert cfg["WorldConfig"]["SaveFileLocation"] == str(
        profile / "Saves/default.vcdbs"
    )
    assert cfg["ModPaths"] == ["Mods", str(profile / "Mods")]
    assert not (runtime / "Mods/personal.zip").exists()
    assert not (runtime / "Vintagestory.exe").exists()
    assert (runtime / "Mods/VSSurvivalMod.dll").exists()
    with pytest.raises(ValueError, match="empty"):
        create_files(first.game, target, "Another", 42500)
    with pytest.raises(ValueError):
        create_files(first.game, first.game / "Data", "Another", 42500)
    assert (first.game / "Mods/personal.zip").is_file()


def test_failed_create_publishes_nothing(first, tmp_path, monkeypatch):
    target = tmp_path / "Blank"
    target.mkdir()
    monkeypatch.setattr(subprocess, "run", Mock(return_value=Mock(returncode=1)))
    with pytest.raises(ValueError, match="could not generate"):
        create_files(first.game, target, "New server", 42500)
    assert list(target.iterdir()) == []


def test_legacy_startup_separate_profiles_and_ports(first, tmp_path):
    second = make_manager(tmp_path, "Coast", 42421)
    write_json(
        first.home / "setup.json",
        dict(
            profile=str(first.profile),
            game=str(first.game),
            startup=dict(auto=True, mode="boot"),
        ),
    )
    fleet = Fleet(first)
    a = first.state.name
    b = fleet.connect(second.profile, second.game)
    assert fleet.targets() == [a]
    fresh = Fleet(Manager(first.home, second.profile, second.game))
    assert fresh.targets() == [a] and len(fresh.listing()) == 2
    assert fresh.connect(second.profile, second.game) == b
    fresh.reserve(fresh.get(a), 42420, tmp_path / "first")
    with pytest.raises(ValueError, match="Port"):
        fresh.reserve(fresh.get(b), 42420, tmp_path / "other")
    with pytest.raises(ValueError, match="save"):
        fresh.reserve(fresh.get(b), 42421, tmp_path / "first")
    with pytest.raises(ValueError, match="unique"):
        fresh.create(
            dict(
                port=42421,
                destination=str(tmp_path / "more"),
                game=str(first.game),
                name="New",
            )
        )
    assert fresh.forget(b) == a and second.profile.exists()
    with pytest.raises(ValueError, match="startup"):
        fresh.forget(a)


def test_tab_scoping_exit_and_startup(first, tmp_path, monkeypatch):
    other = make_manager(tmp_path, "Coast", 42421)
    fleet = Fleet(first)
    b = fleet.connect(other.profile, other.game)
    a = first.state.name
    client = app.build_api(fleet, "test", 8477).test_client()

    def api(key, endpoint, body=None):
        return client.open(
            "http://127.0.0.1:8477/api/" + endpoint,
            method="GET" if body is None else "POST",
            headers={"X-StoryKeeper": "test", "X-Server": key},
            json=body,
        )

    assert api(a, "state").json["name"] == "Valley"
    assert api(b, "state").json["name"] == "Coast"
    assert api("stale", "state").status_code == 400
    assert (
        api(
            a, "jobs", dict(name="Save", action="save", repeat="interval", minutes=5)
        ).status_code
        == 200
    )
    assert not api(b, "state").json["jobs"]
    assert len(api(a, "state").json["jobs"]) == 1
    first.busy = "Profile backup"
    assert api(b, "exit", {}).status_code == 400
    monkeypatch.setattr(app, "register", Mock(return_value="task"))
    assert (
        api(a, "startup", dict(mode="boot", auto=True, targets=[a, b])).status_code
        == 200
    )
    assert fleet.targets() == [a, b]


def archive(mid, version="1.0", deps=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(
            "modinfo.json",
            json.dumps(dict(modid=mid, version=version, dependencies=deps or {})),
        )
    return out.getvalue()


def catalog(monkeypatch, dep="1.0", bad=None):
    rows = []
    data = {}
    for n, (mid, deps) in enumerate(
        [
            ("main", {"lib": dep, "game": "1.22.0"}),
            ("lib", {"base": "", "survival": ""}),
            ("base", {"main": "1.0"}),
        ],
        1,
    ):
        row = dict(
            modid=n,
            urlalias="page" + str(n),
            assetid=100 + n,
            modidstrs=[mid],
            name=mid,
            side="both",
        )
        rows.append(row)
        url = importer.BASE + f"/download/{n}/{mid}.zip"
        release = dict(
            modidstr=mid,
            filename=mid + ".zip",
            mainfile=url,
            modversion="1.0",
            tags=["1.22.7"],
        )
        data[importer.BASE + "/api/mod/" + str(n)] = json.dumps(
            dict(mod=dict(**row, releases=[release]))
        ).encode()
        data[url] = archive(bad if bad and n == 3 else mid, deps=deps)
    data[importer.CATALOG] = json.dumps(dict(mods=rows)).encode()
    monkeypatch.setattr(importer, "fetch", lambda url, limit: data[url])


def test_mixed_links_and_redirects():
    assert importer.parse_list(
        r"https\://mods.vintagestory.at/page1\ [one](https://mods.vintagestory.at/page1#tab) https://mods.vintagestory.at/show/mod/101"
    ) == ["page1", "show/mod/101"]
    with pytest.raises(ValueError):
        importer.parse_list("https://other.com/abc")
    for url in [
        "http://mods.vintagestory.at/",
        "https://mods.vintagestory.at.evil.test",
        "https://127.0.0.1/",
        "https://mods.vintagestory.at@other.test/x",
    ]:
        with pytest.raises(ValueError):
            importer.check_url(url)


def test_release_priority():
    def release(tag, version):
        return dict(tags=[tag], modidstr="mod", filename="mod.zip", modversion=version)

    releases = [
        release("1.23.0", "4.0"),
        release("1.22.9", "3.0"),
        release("1.22.7", "2.5"),
        release("1.22.8", "2.6-rc.2"),
        release("1.22.8", "2.6"),
    ]
    assert importer.select_release(releases, "1.22.8", "mod")[0]["modversion"] == "2.6"
    assert importer.select_release(releases[:3], "1.22.8", "mod")[1] == "1.22.7"
    with pytest.raises(ValueError):
        importer.select_release(releases[:2], "1.22.8", "mod")
    assert importer.version_key("1.0.0-rc.11") < importer.version_key("1.0.0")


def test_import_api(first, monkeypatch):
    catalog(monkeypatch)
    c = app.build_api(first, "test", 8477).test_client()
    headers = {"X-StoryKeeper": "test"}
    base = "http://127.0.0.1:8477/api/moddb/"
    result = c.post(
        base + "check",
        json=dict(
            text="https://mods.vintagestory.at/page1 https://mods.vintagestory.at/show/mod/101"
        ),
        headers=headers,
    )
    assert result.status_code == 200
    for _ in range(150):
        plan = c.get(base + "status", headers=headers).json
        if plan["status"] != "checking":
            break
        time.sleep(0.02)
    assert plan["status"] == "ready" and not first.lib.mods()
    assert [i["kind"] for i in plan["items"]] == [
        "Requested",
        "Dependency",
        "Dependency",
    ]
    assert (
        c.post(base + "install", json=dict(token="old"), headers=headers).status_code
        == 400
    )
    assert (
        c.post(
            base + "install", json=dict(token=plan["token"]), headers=headers
        ).status_code
        == 200
    )
    assert {m["id"] for m in first.lib.mods()} == {"lib", "main", "base"}


def test_installed_transitive_dep_and_stale_review(first, monkeypatch):
    catalog(monkeypatch)
    first.lib.install([("local.zip", archive("lib", deps={"base": ""}))])
    plan = importer.Plan(first, ["page1"])
    plan.run()
    assert plan.status == "ready" and set(plan.files) == {"main", "base"}
    first.lib.install([("new.zip", archive("new"))])
    with pytest.raises(ValueError, match="changed"):
        plan.commit(plan.token)
    assert len(first.lib.mods()) == 2
    plan.discard()


@pytest.mark.parametrize("options", [dict(dep="2.0"), dict(bad="wrong")])
def test_reject_entire_batch(first, monkeypatch, options):
    catalog(monkeypatch, **options)
    plan = importer.Plan(first, ["page1"])
    plan.run()
    assert plan.errors and plan.status == "failed"
    with pytest.raises(ValueError):
        plan.commit(plan.token)
    assert not first.lib.mods()
