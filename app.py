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
from keeper.moddb import ModDB
from keeper.report import inventory
from keeper.server import Manager, launch_command, read
from keeper.windows import register

BASE = Path(__file__).resolve().parent
VERSION = "0.1.1"


def build_api(m, token, port):
    app = Flask(__name__, static_folder=str(BASE / "static"))
    app.config.update(MAX_CONTENT_LENGTH=256 * 1024**2, MAX_FORM_PARTS=100)
    address = "127.0.0.1:" + str(port)
    moddb = ModDB(m.home)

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
        return jsonify(m.summary(int(request.args.get("after", 0))))

    @app.post("/api/setup")
    def setup():
        body = request.get_json()
        with m.lock:
            m.ensure_idle()
            p = Path(body["profile"].strip().strip('"')).expanduser().resolve()
            if (p / "Profile/serverconfig.json").is_file() and not (
                p / "serverconfig.json"
            ).is_file():
                p = p / "Profile"
            if not (p / "serverconfig.json").is_file():
                raise ValueError(
                    "Choose the directory containing serverconfig.json, or its pack root."
                )
            if not isinstance(read(p / "serverconfig.json", {}), dict):
                raise ValueError("Invalid serverconfig.json")
            g = Path(body["game"].strip().strip('"')).expanduser().resolve()
            if g.is_file():
                g = g.parent
            launch_command(g, p)
            m.activate(p, g)
            cfg = read(m.home / "setup.json", {})
            write_json(
                m.home / "setup.json", {**cfg, "profile": str(p), "game": str(g)}
            )
        return jsonify(message="Profile connected")

    @app.post("/api/startup")
    def startup():
        body = request.get_json()
        with m.lock:
            mode, auto = body["mode"], bool(body["auto"])
            if mode != "off" and not (m.profile / "serverconfig.json").is_file():
                raise ValueError("Connect a server profile first.")
            task = register(m.home, mode, auto)
            cfg = read(m.home / "setup.json", {})
            cfg["startup"] = dict(mode=mode, auto=auto, task=task)
            write_json(m.home / "setup.json", cfg)
        return jsonify(message="Windows startup preference saved")

    @app.post("/api/action")
    def action():
        data = request.get_json()
        return jsonify(message=m.action(data["action"], data.get("command", "")))

    @app.post("/api/exit")
    def exit_app():
        with m.lock:
            if m.proc or m.busy:
                raise ValueError(
                    "Stop the server and wait for backups to finish before exiting."
                )
            m.shutting = True
            threading.Timer(0.5, m.done.set).start()
        return jsonify(message="StoryKeeper closed. You can close this tab.")

    @app.post("/api/jobs")
    def jobs():
        m.job(request.get_json())
        return jsonify(message="Schedule updated")

    @app.get("/api/mods")
    def mods():
        with m.lock:
            return jsonify(m.lib.mods())

    @app.get("/api/report")
    def report():
        with m.lock:
            title, mods = m.summary(0)["name"], m.lib.mods()
        # Keep network I/O outside the game process and scheduler lock.
        links, status = moddb.lookup(mods)
        data = inventory(title, mods, links, status)
        return send_file(
            io.BytesIO(data),
            mimetype="application/pdf",
            as_attachment=True,
            download_name="StoryKeeper-mods.pdf",
        )

    @app.post("/api/mods")
    def install():
        files = [(f.filename, f.read()) for f in request.files.getlist("files")]
        with m.lock:
            m.ensure_idle()
            if not (m.profile / "serverconfig.json").is_file():
                raise ValueError("Connect a profile first.")
            count = m.lib.install(files)
            m.notice(f"Installed {count} mod file(s)")
        return jsonify(message="Installed " + str(count) + " mod file(s)")

    @app.post("/api/remove")
    def remove():
        data = request.get_json()
        with m.lock:
            m.ensure_idle()
            path = m.lib.remove(data["file"], data["stamp"])
            m.notice("Removed " + data["file"])
        return jsonify(message="Removed. Recovery copy in " + str(Path(path).parent))

    @app.get("/api/configs")
    def configs():
        with m.lock:
            return jsonify(m.lib.configs())

    @app.get("/api/config")
    def config():
        with m.lock:
            return jsonify(m.lib.config(request.args["name"]))

    @app.post("/api/config")
    def save():
        data = request.get_json()
        with m.lock:
            m.ensure_idle()
            m.lib.save(data["name"], data["rev"], data["raw"])
            m.notice("Updated " + data["name"])
        return jsonify(message="Saved with a recovery copy")

    @app.get("/api/backup")
    def download():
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
    manager = Manager(home, profile, game)
    token = secrets.token_urlsafe(32)
    link = url + "#" + token
    svc = create_server(
        build_api(manager, token, port),
        host="127.0.0.1",
        port=port,
        threads=6,
        max_request_body_size=268435456,
    )
    cfg.update(port=port, profile=str(profile), game=str(game))
    write_json(home / "setup.json", cfg)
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
    threading.Thread(target=manager.loop, daemon=True).start()
    if args.start:
        try:
            manager.action("start")
        except Exception as exc:
            manager.notice("Automatic start failed · " + str(exc))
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
