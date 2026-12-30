import hashlib
import io
import json
import time
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest

import app
from keeper import importer as db, selfupdate as gh, updates
from keeper.files import write_json
from keeper.fleet import Fleet
from keeper.server import Manager


def archive(name, data):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, data)
    return buf.getvalue()


def mod(version, mid="sample", **deps):
    return archive(
        "modinfo.json", json.dumps(dict(modid=mid, version=version, dependencies=deps))
    )


def setup(tmp_path, name):
    game = tmp_path / "game"
    (game / "assets").mkdir(exist_ok=True, parents=True)
    (game / "assets/version-1.22.8.txt").touch()
    (game / "VintagestoryServer.exe").touch(mode=0o755)
    (game / "VintagestoryServer").touch(mode=0o755)
    profile = tmp_path / name
    write_json(profile / "serverconfig.json", dict(WorldConfig={}))
    return Manager(tmp_path / "keeper", profile, game)


@pytest.fixture
def fleet(tmp_path):
    first = setup(tmp_path, "one")
    first.lib.install([("original.zip", mod("1.9.0"))])
    return Fleet(first)


def wait(controller):
    for _ in range(200):
        result = controller.public()
        if result["status"] != "checking":
            return result
        time.sleep(0.01)
    raise AssertionError("Timeout")


URL = db.BASE + "/download/77/sample.zip"


@pytest.fixture
def remote(monkeypatch):
    row = dict(modid=1, assetid=10, modidstrs=["sample"], side="both")

    def release(v, tag):
        return dict(
            modidstr="sample",
            modversion=v,
            tags=[tag],
            mainfile=URL,
            filename="next.zip",
            releaseid=77,
        )

    exact = release("1.10.0", "1.22.8")
    releases = [
        exact,
        release("3.0.0", "1.23.0"),
        release("2.0.0", "1.22.7"),
        release("4.0.0-rc.1", "1.22.8"),
        release("1.9.0", "1.22.7"),
        release("1.8.0", "1.22.8"),
    ]
    responses = {
        db.BASE + "/api/mod/sample": dict(mod=dict(**row, releases=releases)),
        URL: mod("1.10.0", game="1.22.8"),
    }
    calls = []

    def fetch(url, limit):
        calls.append(url)
        if url == URL:
            return responses[url]
        return json.dumps(responses[url]).encode()

    monkeypatch.setattr(db, "fetch", fetch)
    return responses, calls, exact


def test_skip_unrecognized_local_build(remote):
    with pytest.raises(ValueError, match="release history"):
        updates.candidate("sample", "1.4.1", "1.22.8")
    assert db.CATALOG not in remote[1]
    with pytest.raises(ValueError, match="changed"):
        updates.candidate("sample", "1.9.0", "1.22.8", 999)


def test_preferences_required_and_per_server(fleet, tmp_path, remote):
    a = fleet.get()
    other = setup(tmp_path, "two")
    b = fleet.connect(other.profile, other.game)
    client = app.build_api(fleet, "t", 8477).test_client()

    def save(body):
        return client.post(
            "http://127.0.0.1:8477/api/updates/settings",
            headers={"X-Server": a.state.name, "X-StoryKeeper": "t"},
            json=body,
        )

    for target in ("", "1.22", "bad", "1.22.*", None):
        assert save(dict(enabled=True, target=target)).status_code == 400
    assert save(dict(enabled=True, target="1.22.8")).status_code == 200
    assert not fleet.get(b).updates.choice
    relaunched = Fleet(Manager(a.home, a.profile, a.game))
    try:
        relaunched.run(False)
        result = wait(relaunched.get().updates)
        assert result["target"] == "1.22.8" and result["items"][0]["new"] == "1.10.0"
        assert relaunched.get(b).updates.public()["status"] == "idle"
        assert URL not in remote[1]
    finally:
        relaunched.shutdown()
    assert save(dict(enabled=False)).json["choice"] == ""


def test_update_commit_and_backup(fleet, remote):
    m = fleet.get()
    m.updates.start()
    result = wait(m.updates)
    assert result["items"][0]["new"] == "1.10.0" and URL not in remote[1]
    with pytest.raises(ValueError):
        m.updates.install("wrong", ["sample"])
    m.status = "online"
    with pytest.raises(ValueError):
        m.updates.install(result["token"], ["sample"])
    m.status = "offline"
    backup = m.updates.install(result["token"], ["sample"])
    assert (
        db.validate_zip((Path(backup) / "original.zip").read_bytes())["version"]
        == "1.9.0"
    )
    assert [i["version"] for i in m.lib.mods()] == ["1.10.0"]
    assert not m.updates.public()["items"] and not m.busy


@pytest.mark.parametrize(
    "failure",
    [
        "game",
        "selected",
        "tag",
        "identity",
        "minimum",
        "dependency",
        "collision",
        "changed",
        "offline",
    ],
)
def test_updates_fail_closed(fleet, remote, monkeypatch, failure):
    m = fleet.get()
    data, calls, release = remote
    target = "1.23.0" if failure == "selected" else "1.22.8"
    monkeypatch.setattr(updates, "latest_game", lambda: target)
    m.updates.configure("latest")
    m.updates.start()
    result = wait(m.updates)
    assert result["target"] == target
    if failure == "game":
        (m.game / "assets/version-1.22.8.txt").rename(
            m.game / "assets/version-1.22.9.txt"
        )
    elif failure == "tag":
        release["tags"] = ["1.22.7"]
    elif failure == "identity":
        data[URL] = mod("1.10.0", "wrong")
    elif failure == "minimum":
        data[URL] = mod("1.10.0", game="1.23.0")
    elif failure == "dependency":
        data[URL] = mod("1.10.0", missing="1")
    elif failure == "collision":
        (m.profile / "Mods/next.zip").write_bytes(b"existing")
    elif failure == "changed":
        (m.profile / "Mods/original.zip").write_bytes(mod("1.9.2"))
    elif failure == "offline":
        monkeypatch.setattr(updates, "latest_game", Mock(side_effect=OSError()))
    before = {f.name: f.read_bytes() for f in (m.profile / "Mods").iterdir()}
    with pytest.raises((ValueError, OSError)):
        m.updates.install(result["token"], ["sample"])
    assert before == {f.name: f.read_bytes() for f in (m.profile / "Mods").iterdir()}
    if failure in ("game", "tag", "selected", "changed", "offline"):
        assert URL not in calls
    assert not m.busy


def test_stable_game_version_skips_prereleases(monkeypatch):
    monkeypatch.setattr(
        updates,
        "urlopen",
        lambda *a, **k: io.BytesIO(b'{"1.22.9":{},"1.23.0-rc.1":{},"1.22.10":{}}'),
    )
    assert updates.latest_game() == "1.22.10"


@pytest.fixture
def release(monkeypatch):
    package = archive("StoryKeeper.exe", b"MZfixture")
    name = "StoryKeeper-0.10.0-windows-x64.zip"
    asset = dict(
        name=name,
        state="uploaded",
        browser_download_url=gh.ROOT + "v0.10.0/" + name,
        digest="sha256:" + hashlib.sha256(package).hexdigest(),
        size=len(package),
    )
    row = dict(tag_name="v0.10.0", assets=[asset], prerelease=True)

    def fetch(url, limit):
        if url == gh.FEED:
            return json.dumps([dict(tag_name="v9.0.0", draft=True), row]).encode()
        assert url == asset["browser_download_url"]
        return package

    monkeypatch.setattr(gh, "fetch", fetch)
    return asset


def test_wrapper_verifies_before_handoff(fleet, release, monkeypatch):
    wrapper = gh.WrapperUpdates(fleet, "0.9.0", 8477)
    wrapper.data["supported"] = True
    wrapper.check()
    info = wait(wrapper)
    assert info["available"] and info["preview"]
    handoff = Mock()
    monkeypatch.setattr(gh, "launch_helper", handoff)
    fleet.get().busy = "Updating mods"
    with pytest.raises(ValueError):
        wrapper.install(info["latest"])
    fleet.get().busy = None
    with pytest.raises(ValueError):
        wrapper.install("0.12.0")
    assert not handoff.called
    wrapper.install(info["latest"])
    assert handoff.call_args.args[1] == b"MZfixture"
    assert fleet.get().shutting


def test_wrapper_rejects_wrong_digest_or_repository(fleet, release):
    wrapper = gh.WrapperUpdates(fleet, "0.11.0", 8477)
    wrapper._check()
    assert not wrapper.public()["available"]
    release["digest"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="checksum"):
        gh.verified_exe(gh.newest())
    release["browser_download_url"] = "https://example.org/StoryKeeper.zip"
    with pytest.raises(ValueError):
        gh.newest()
