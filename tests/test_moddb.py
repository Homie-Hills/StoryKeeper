import io
import json
import os
from unittest.mock import Mock

from pypdf import PdfReader

import app
from keeper import moddb
from keeper.files import write_json
from keeper.importer import parse_list
from keeper.server import Manager


def test_catalog_uses_asset_ids_and_skips_ambiguous_matches():
    data = {
        "statuscode": "200",
        "mods": [
            {"assetid": 38, "modid": 24, "modidstrs": ["Alpha", "beta", "alpha"]},
            {"assetid": 39, "modidstrs": ["BETA"]},
            {"assetid": "bad", "modidstrs": ["invalid"]},
            {"assetid": 40, "modidstrs": None},
            {"assetid": 41, "type": "other", "modidstrs": ["other"]},
        ],
    }
    assert moddb.index_catalog(data) == {"alpha": 38}


def test_refresh_and_offline_use(tmp_path, monkeypatch):
    client = moddb.ModDB(tmp_path)
    fetch = Mock(side_effect=[OSError(), {"alpha": 38}, ValueError(), {"alpha": 99}])
    monkeypatch.setattr(moddb, "fetch_index", fetch)
    mods = [{"id": "Alpha"}, {"id": "unknown"}]
    assert client.lookup([{"id": ""}]) == ({}, "none")
    assert client.lookup(mods) == ({}, "offline")
    links = {"alpha": "https://mods.vintagestory.at/show/mod/38"}
    assert client.lookup(mods) == (links, "current")
    assert moddb.ModDB(tmp_path).lookup(mods) == (links, "current")
    assert fetch.call_count == 2
    os.utime(client.path, (1, 1))
    assert client.lookup(mods) == (links, "stale")
    assert client.lookup(mods)[0]["alpha"].endswith("/99")


def test_exported_annotations_and_privacy(tmp_path, monkeypatch):
    profile = tmp_path / "Profile"
    write_json(profile / "serverconfig.json", {"WorldConfig": {}})
    manager = Manager(tmp_path / "home", profile, tmp_path / "game")
    rows = [
        dict(id=f"example{i}", name=f"Example {i}", file=f"example{i}.zip")
        for i in range(21)
    ]
    monkeypatch.setattr(manager.lib, "mods", lambda: rows)
    catalog = {
        "statuscode": "200",
        "mods": [
            {"modidstrs": ["EXAMPLE0"], "assetid": 38},
            {"modidstrs": ["example19"], "assetid": 91},
        ],
    }
    fetch = Mock(return_value=io.BytesIO(json.dumps(catalog).encode()))
    monkeypatch.setattr(moddb, "urlopen", fetch)
    client = app.build_api(manager, "test", 8477).test_client()
    response = client.get(
        "http://127.0.0.1:8477/api/report", headers={"X-StoryKeeper": "test"}
    )
    assert response.status_code == 200
    assert fetch.call_count == 1
    request = fetch.call_args.args[0]
    assert request.full_url == "https://mods.vintagestory.at/api/mods"
    assert request.data is None
    pdf = PdfReader(io.BytesIO(response.data))
    assert len(pdf.pages) == 2
    for page, asset in zip(pdf.pages, [38, 91]):
        assert "2 of 21 linked" in page.extract_text()
        assert len(page["/Annots"]) == 1
        annotation = page["/Annots"][0].get_object()
        assert annotation["/Subtype"] == "/Link"
        assert (
            annotation["/A"]["/URI"] == f"https://mods.vintagestory.at/show/mod/{asset}"
        )
        assert annotation["/Rect"][0] < 73 < annotation["/Rect"][2] < 292


def test_link_export_round_trip_and_omissions(tmp_path, monkeypatch):
    profile = tmp_path / "Profile"
    write_json(profile / "serverconfig.json", {"WorldConfig": {}})
    manager = Manager(tmp_path / "home", profile, tmp_path / "game")
    rows = [
        dict(id=mid, file=f"{mid}.zip")
        for mid in ("Alpha", "beta", "oldalpha", "unknown")
    ] + [dict(id="", file="unidentified.dll")]
    monkeypatch.setattr(manager.lib, "mods", lambda: rows)
    monkeypatch.setattr(
        moddb, "fetch_index", lambda: {"alpha": 9, "beta": 38, "oldalpha": 9}
    )
    client = app.build_api(manager, "test", 8477).test_client()
    url = "http://127.0.0.1:8477/api/report/links"
    assert client.get(url).status_code == 401
    data = client.get(url, headers={"X-StoryKeeper": "test"}).get_json()
    assert data["count"] == 2
    assert data["missing"] == ["unknown.zip", "unidentified.dll"]
    assert data["text"].splitlines() == [
        "https://mods.vintagestory.at/show/mod/9",
        "https://mods.vintagestory.at/show/mod/38",
    ]
    assert parse_list(data["text"]) == ["show/mod/9", "show/mod/38"]


def test_link_export_without_catalog(tmp_path, monkeypatch):
    profile = tmp_path / "Profile"
    write_json(profile / "serverconfig.json", {"WorldConfig": {}})
    manager = Manager(tmp_path / "home", profile, tmp_path / "game")
    monkeypatch.setattr(manager.lib, "mods", lambda: [dict(id="demo", file="demo.zip")])
    monkeypatch.setattr(moddb, "fetch_index", Mock(side_effect=OSError()))
    client = app.build_api(manager, "test", 8477).test_client()
    data = client.get(
        "http://127.0.0.1:8477/api/report/links", headers={"X-StoryKeeper": "test"}
    ).get_json()
    assert data["status"] == "offline" and data["text"] == ""
    assert data["missing"] == ["demo.zip"]
