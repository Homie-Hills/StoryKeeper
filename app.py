"""StoryKeeper local-only HTTP control panel."""

import argparse
import hmac
import io
import os
import secrets
import signal
import sys
import threading
import webbrowser
from pathlib import Path

import psutil
from flask import Flask, jsonify, request, send_file
from waitress import create_server
from werkzeug.exceptions import HTTPException

from keeper.files import write_json
from keeper.fleet import Fleet, directory, game_path, game_version
from keeper.importer import MAX_FILES, Plan, parse_list
from keeper.moddb import ModDB
from keeper.report import inventory
from keeper.selfupdate import WrapperUpdates
from keeper.server import Manager, read
from keeper.windows import register

BASE = Path(__file__).resolve().parent
VERSION = "0.3.0"


def build_api(manager, token, port, updates=None):
    fleet = manager if isinstance(manager, Fleet) else Fleet(manager)
    wrapper = updates or WrapperUpdates(fleet, VERSION, port)

    def selected():
        return fleet.get(request.headers.get("X-Server"))

    app = Flask(__name__, static_folder=str(BASE / "static"))
    app.config.update(MAX_CONTENT_LENGTH=256 * 1024**2, MAX_FORM_PARTS=100)
    address = "127.0.0.1:" + str(port)
    moddb = ModDB(fleet.home)

    @app.before_request
    def authenticate():
        if request.host != address:
            return "Local address only", 403
        if request.path.startswith("/api/"):
            if (
                request.headers.get("Origin", "http://" + address)
                != "http://" + address
            ):
                return "Origin rejected", 403
            if not hmac.compare_digest(
                request.headers.get("X-StoryKeeper", "").encode(), token.encode()
            ):
                return jsonify(error="Open the private link from StoryKeeper."), 401

    @app.after_request
    def headers(resp):
        resp.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'; base-uri 'none'",
                "Referrer-Policy": "no-referrer",
            }
        )
        return resp

    @app.errorhandler(Exception)
    def error(exc):
        if isinstance(exc, HTTPException):
            return jsonify(error=exc.description), exc.code
        return jsonify(error=str(exc)[:500]), 400

    @app.get("/")
    def page():
        return app.send_static_file("index.html")

    @app.get("/api/state")
    def summary():
        m = selected()
        data = m.summary(int(request.args.get("after", 0)))
        data.update(
            id=m.state.name,
            servers=fleet.listing(),
            gameVersion=game_version(m.game),
            source=str(Path(os.environ.get("APPDATA", Path.home())) / "Vintagestory"),
            installing=fleet.creating,
            wrapper=wrapper.public(),
            updates=m.updates.public(),
        )
        return jsonify(data)

    @app.post("/api/setup")
    def setup():
        body = request.get_json()
        key = fleet.connect(directory(body["profile"]), game_path(body["game"]))
        return jsonify(message="Profile connected", id=key)

    @app.get("/api/servers/port")
    def free_port():
        return jsonify(port=fleet.next_port())

    @app.post("/api/servers/create")
    def create():
        key = fleet.create(request.get_json())
        return jsonify(id=key, message="Server created")

    @app.post("/api/servers/forget")
    def forget():
        return jsonify(id=fleet.forget(request.get_json()["id"]))

    @app.post("/api/startup")
    def startup():
        body = request.get_json()
        with fleet.lock:
            mode = body["mode"]
            targets = (
                body.get("targets", [selected().state.name])
                if body["auto"] and mode != "off"
                else []
            )
            if not isinstance(targets, list) or (
                mode != "off" and body["auto"] and not targets
            ):
                raise ValueError("Select a server to start.")
            for key in targets:
                if (
                    not key
                    or not (fleet.get(key).profile / "serverconfig.json").is_file()
                ):
                    raise ValueError("Choose an available server.")
            task = register(fleet.home, mode, bool(targets))
            fleet.save(
                startup=dict(
                    mode=mode,
                    auto=bool(targets),
                    task=task,
                    targets=list(dict.fromkeys(targets)),
                )
            )
        return jsonify(message="Windows startup preference saved")

    @app.post("/api/action")
    def action():
        data = request.get_json()
        return jsonify(
            message=selected().action(data["action"], data.get("command", ""))
        )

    @app.post("/api/exit")
    def exit_app():
        fleet.request_exit()
        return jsonify(message="StoryKeeper closed. You can close this tab.")

    @app.post("/api/wrapper/check")
    def check_wrapper():
        wrapper.check()
        return jsonify(wrapper.public())

    @app.post("/api/wrapper/update")
    def update_wrapper():
        wrapper.install(request.get_json()["version"])
        return jsonify(message="Update verified. StoryKeeper is restarting.")

    @app.post("/api/updates/settings")
    def update_settings():
        m = selected()
        body = request.get_json()
        if not (m.profile / "serverconfig.json").is_file():
            raise ValueError("Connect a server first.")
        if type(body.get("enabled")) is not bool or (
            body["enabled"] and not body.get("target")
        ):
            raise ValueError("Choose Latest or a numbered game version.")
        m.updates.configure(body["target"] if body["enabled"] else "")
        return jsonify(m.updates.public())

    @app.post("/api/updates/check")
    def check_mods():
        m = selected()
        m.updates.start()
        return jsonify(m.updates.public())

    @app.post("/api/updates/install")
    def install_updates():
        body = request.get_json()
        backup = selected().updates.install(body["token"], body["ids"])
        return jsonify(message="Mods updated. Originals saved in " + backup)

    @app.post("/api/moddb/check")
    def check_list():
        m = selected()
        with m.lock:
            m.ensure_idle()
            if not (m.profile / "serverconfig.json").is_file():
                raise ValueError("Connect a server first.")
            previous = getattr(m, "plan", None)
            if previous:
                if previous.status == "checking":
                    raise ValueError("A list is already being checked.")
            plan = Plan(m, parse_list(request.get_json()["text"]))
            if previous:
                previous.discard()
            m.plan = plan
            threading.Thread(target=m.plan.run, daemon=True).start()
            return jsonify(m.plan.public())

    @app.get("/api/moddb/status")
    def check_status():
        plan = getattr(selected(), "plan", None)
        return jsonify(plan.public() if plan else None)

    @app.post("/api/moddb/cancel")
    def discard():
        m = selected()
        with m.lock:
            plan = getattr(m, "plan", None)
            if plan and plan.token == request.get_json()["token"]:
                plan.discard()
                m.plan = None
        return jsonify(message="Discarded")

    @app.post("/api/moddb/install")
    def install_plan():
        m = selected()
        with m.lock:
            if not getattr(m, "plan", None):
                raise ValueError("Check the list first.")
            count = m.plan.commit(request.get_json()["token"])
            m.updates.reset()
            m.plan = None
        return jsonify(message=f"Installed {count} mod file(s)")

    @app.post("/api/jobs")
    def jobs():
        m = selected()
        m.job(request.get_json())
        return jsonify(message="Schedule updated")

    @app.get("/api/mods")
    def mods():
        m = selected()
        with m.lock:
            return jsonify(m.lib.mods())

    @app.get("/api/report")
    @app.get("/api/report/links")
    def report():
        m = selected()
        with m.lock:
            title, mods = m.summary(0)["name"], m.lib.mods()
        # Keep network I/O outside the game process and scheduler lock.
        links, status = moddb.lookup(mods)
        if request.path.endswith("/links"):
            # Preserve inventory order and emit one URL per project, even if
            # multiple local IDs resolve to the same ModDB page.
            pages = {}
            missing = []
            for mod in mods:
                url = links.get(mod["id"].casefold())
                if url:
                    pages[url] = None
                else:
                    missing.append(mod["file"])
            return jsonify(
                text="".join(url + "\n" for url in pages),
                count=len(pages),
                missing=missing,
                status=status,
                limit=MAX_FILES,
            )
        data = inventory(title, mods, links, status)
        return send_file(
            io.BytesIO(data),
            mimetype="application/pdf",
            as_attachment=True,
            download_name="StoryKeeper-mods.pdf",
        )

    @app.post("/api/mods")
    def install():
        m = selected()
        files = [(f.filename, f.read()) for f in request.files.getlist("files")]
        with m.lock:
            m.ensure_idle()
            if not (m.profile / "serverconfig.json").is_file():
                raise ValueError("Connect a profile first.")
            count = m.lib.install(files)
            m.updates.reset()
            m.notice(f"Installed {count} mod file(s)")
        return jsonify(message="Installed " + str(count) + " mod file(s)")

    @app.post("/api/remove")
    def remove():
        m = selected()
        data = request.get_json()
        with m.lock:
            m.ensure_idle()
            path = m.lib.remove(data["file"], data["stamp"])
            m.updates.reset()
            m.notice("Removed " + data["file"])
        return jsonify(message="Removed. Recovery copy in " + str(Path(path).parent))

    @app.get("/api/configs")
    def configs():
        m = selected()
        with m.lock:
            return jsonify(m.lib.configs())

    @app.get("/api/config")
    def config():
        m = selected()
        with m.lock:
            return jsonify(m.lib.config(request.args["name"]))

    @app.post("/api/config")
    def save():
        m = selected()
        data = request.get_json()
        with m.lock:
            m.ensure_idle()
            m.lib.save(data["name"], data["rev"], data["raw"])
            m.notice("Updated " + data["name"])
        return jsonify(message="Saved with a recovery copy")

    @app.get("/api/backup")
    def download():
        m = selected()
        with m.lock:
            match = next(
                (
                    b
                    for b in m.backups()
                    if b["name"] == request.args["name"]
                    and b["type"] == request.args["type"]
                ),
                None,
            )
            if not match or m.busy:
                raise ValueError("Archive unavailable.")
            return send_file(match["path"], as_attachment=True)

    return app


def run():
    parser = argparse.ArgumentParser(
        description="StoryKeeper · local Vintage Story server wrapper"
    )
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--game", type=Path)
    parser.add_argument("--home", type=Path, default=Path.home() / ".storykeeper")
    parser.add_argument("--port", type=int)
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--background", action="store_true")
    args = parser.parse_args()
    home = args.home.resolve()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    cfg = read(home / "setup.json", {})
    port = args.port or cfg.get("port", 8477)
    url = f"http://127.0.0.1:{port}/"
    session = home / "session.json"
    if session.exists():
        info = read(session, {})
        try:
            owner = psutil.Process(info["pid"])
            active = abs(owner.create_time() - info["started"]) < 0.1
        except (psutil.Error, KeyError):
            active = False
        if active:
            if not args.background:
                if not args.no_browser:
                    webbrowser.open(info["link"])
                print("Already running:", info["link"])
            return
    fallback = Path(sys.executable).parent if getattr(sys, "frozen", False) else BASE
    auto = next(
        (
            p
            for root in (Path.cwd(), fallback, fallback.parent)
            for p in (root / "Profile", root)
            if (p / "serverconfig.json").is_file()
        ),
        home / "unconfigured",
    )
    profile = (args.profile or Path(cfg.get("profile", auto))).expanduser().resolve()
    if (
        not (profile / "serverconfig.json").exists()
        and (profile / "Profile/serverconfig.json").exists()
    ):
        profile = profile / "Profile"
    game = (
        (
            args.game
            or Path(
                os.environ.get("VS_GAME")
                or cfg.get(
                    "game", Path(os.getenv("APPDATA", Path.home())) / "Vintagestory"
                )
            )
        )
        .expanduser()
        .resolve()
    )
    if game.is_file():
        game = game.parent
    manager = Fleet(Manager(home, profile, game))
    updates = WrapperUpdates(manager, VERSION, port)
    token = secrets.token_urlsafe(32)
    link = url + "#" + token
    svc = create_server(
        build_api(manager, token, port, updates),
        host="127.0.0.1",
        port=port,
        threads=6,
        max_request_body_size=268435456,
    )
    manager.save(port=port)
    write_json(
        session,
        dict(pid=os.getpid(), started=psutil.Process().create_time(), link=link),
    )
    if not args.background:
        print(
            "StoryKeeper", VERSION, "· Open this private local link:", link, flush=True
        )
        if not args.no_browser:
            webbrowser.open(link)
    manager.run(args.start)
    updates.check()
    signal.signal(signal.SIGTERM, lambda *_: manager.done.set())
    try:
        while not manager.done.is_set():
            svc.asyncore.loop(timeout=0.25, count=1, map=svc._map)
    except KeyboardInterrupt:
        pass
    finally:
        svc.task_dispatcher.shutdown()
        svc.asyncore.close_all(svc._map)
        manager.shutdown()
        session.unlink(missing_ok=True)


if __name__ == "__main__":
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    run()
