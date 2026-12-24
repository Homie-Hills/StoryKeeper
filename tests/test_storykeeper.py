"""Run with python -m pytest. Tests use isolated profiles and no game files."""

import io
import json
import os
import subprocess
import time
import zipfile
from datetime import datetime
from unittest.mock import Mock

import pytest

import app
from keeper.files import field_path, write_json
from keeper.scheduler import new_job, next_run
from keeper.server import Manager
from keeper.windows import SCRIPT, task_spec


@pytest.fixture
def server(tmp_path):
    profile = tmp_path / "Profile"
    write_json(
        profile / "serverconfig.json",
        {"WorldConfig": {"WorldConfiguration": {}}, "Port": 42420},
    )
    write_json(
        profile / "ModConfig/Test/deep.json", {"flags": [True, False], "days": 12}
    )
    return Manager(tmp_path / "wrapper", profile, tmp_path / "game")


def test_auth(server):
    c = app.build_api(server, "test", 8477).test_client()
    path = "http://127.0.0.1:8477/api/state"
    key = {"X-StoryKeeper": "test"}
    assert c.get(path).status_code == 401
    assert (
        c.get(path, headers={**key, "Origin": "http://other.invalid"}).status_code
        == 403
    )
    assert c.get(path, headers={**key, "Host": "other.invalid"}).status_code == 403
    assert c.get(path, headers=key).json["status"] == "offline"


def test_revision_and_copy(server):
    lib = server.lib
    name = "ModConfig/Test/deep.json"
    original = lib.config(name)
    lib.save(name, original["rev"], '{"days":13}')
    assert lib.config(name)["value"] == {"days": 13}
    with pytest.raises(ValueError, match="changed"):
        lib.save(name, original["rev"], "{}")
    old = next((server.state / "revisions").rglob("deep.json"))
    assert json.loads(old.read_bytes()) == original["value"]
    with pytest.raises(ValueError):
        lib.save(name, lib.config(name)["rev"], "{")
    with pytest.raises(ValueError):
        lib.config("../outside.json")
    with pytest.raises(ValueError):
        field_path(server.profile, "Mods/../serverconfig.json")


def test_preserve_ini(server):
    name = "ModConfig/example.cfg"
    path = server.profile / name
    path.write_bytes(b"[test]\r\nsize = 2 ; comment\r\n")
    doc = server.lib.config(name)
    server.lib.save(name, doc["rev"], doc["raw"].replace("2", "3"))
    assert path.read_bytes() == b"[test]\r\nsize = 3 ; comment\r\n"


def mod(extra="data.json"):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr(
            "modinfo.json", '{"modid":"example","version":"2.4","name":"Example"}'
        )
        z.writestr(extra, "{}")
        z.writestr(
            "worldconfig.json",
            '{"worldConfigAttributes":[{"code":"test","values":["a","b"]}]}',
        )
    return data.getvalue()


def test_mod_lifecycle_and_report(server):
    lib = server.lib
    with pytest.raises(ValueError):
        lib.install([("demo.zip", mod()), ("invalid.zip", mod("../data"))])
    assert not lib.mods()
    lib.install([("demo.zip", mod())])
    m = lib.mods()[0]
    assert lib.schema()["test"]["values"] == ["a", "b"]
    assert app.inventory("Test", [m] * 40).startswith(b"%PDF")
    with pytest.raises(ValueError):
        lib.install([("other.zip", mod())])
    with pytest.raises(ValueError):
        lib.remove("demo.zip", "stale")
    copy = lib.remove("demo.zip", m["stamp"])
    assert not lib.mods() and zipfile.is_zipfile(copy)


def test_schedule_persistence_and_dispatch(server):
    server.job(
        dict(
            name="Market",
            action="command",
            repeat="interval",
            minutes=7,
            command="/time",
        )
    )
    reloaded = Manager(server.home, server.profile, server.game)
    job = reloaded.jobs[0]
    reloaded.action = Mock(return_value="ok")
    reloaded.tick(job["next"] + 91)
    reloaded.action.assert_not_called()
    now = job["next"]
    reloaded.tick(now)
    reloaded.tick(now)
    reloaded.action.assert_called_once_with("command", "/time")
    assert job["next"] == now + 420
    reloaded.job(dict(id=job["id"], remove=True))
    assert reloaded.jobs == []


def test_weekly():
    t = datetime(2026, 1, 5, 10)
    job = new_job(
        dict(name="Backup", action="backup", repeat="weekly", at="09:00", days=[0])
    )
    assert datetime.fromtimestamp(next_run(job, t.timestamp())) == datetime(
        2026, 1, 12, 9
    )


def test_online_commands(server):
    server.status = "online"
    server.proc = Mock()
    server.proc.poll.return_value = None
    with pytest.raises(ValueError):
        server.ensure_idle()
    server.action("save")
    server.proc.stdin.write.assert_called_with("/autosavenow\n")
    server.action("command", "announce Evening\n/time")
    server.proc.stdin.write.assert_called_with("/time\n")
    server.action("backup")
    assert server.proc.stdin.write.call_args.args[0].startswith(
        "/genbackup StoryKeeper-"
    )
    with pytest.raises(ValueError):
        server.action("restart")


def test_offline_backup(server):
    write_json(server.profile / "Logs/test.json", {})
    server.action("backup")
    until = time.time() + 10
    while server.busy and time.time() < until:
        time.sleep(0.05)
    with zipfile.ZipFile(server.backups()[0]["path"]) as z:
        assert not z.testzip()
        assert "serverconfig.json" in z.namelist()
        assert "ModConfig/Test/deep.json" in z.namelist()
        assert "Logs/test.json" not in z.namelist()


def test_startup(server, monkeypatch):
    spec = task_spec(server.home / "two words", "boot", True)
    assert (
        "--background --start" in spec["SK_ARGS"]
        and '"two words"' not in spec["SK_ARGS"]
    )
    assert "--start" not in task_spec(server.home, "login", False)["SK_ARGS"]
    with pytest.raises(ValueError):
        task_spec(server.home, "bad", True)
    register = Mock(return_value=spec["SK_NAME"])
    monkeypatch.setattr(app, "register", register)
    c = app.build_api(server, "test", 8477).test_client()
    r = c.post(
        "http://127.0.0.1:8477/api/startup",
        headers={"X-StoryKeeper": "test"},
        json={"mode": "boot", "auto": True},
    )
    assert r.status_code == 200
    register.assert_called_once_with(server.home, "boot", True)
    assert server.summary(0)["startup"]["auto"]


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_powershell_syntax():
    # Parse only. Never register anything during tests.
    subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$ErrorActionPreference='Stop';[void][scriptblock]::Create($env:SK_SOURCE)",
        ],
        env={**os.environ, "SK_SOURCE": SCRIPT},
        check=True,
    )
