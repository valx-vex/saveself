"""`saveself`, alone: a page in your browser, served by this program, on this computer only.

It listens on 127.0.0.1 and nowhere else. Every request must carry the key that was in the address the program opened,
and must be addressed to this computer by name, so another site open in the same browser cannot speak to it. The page
loads nothing from the network, and nothing is sent anywhere.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import gestures
from ..leave import project_folder
from .library import Library

STATIC = Path(__file__).resolve().parent / "static"
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.css": ("app.css", "text/css; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript; charset=utf-8")}
FONTS = {f"/fonts/{f.name}": f for f in (STATIC / "fonts").glob("*.woff2")}  # the only files beside those three
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; font-src 'self'; "
          "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
SMALL = 64 * 1024
OPEN = ".open.json"  # where the page that is open now can be found: a second start shows that one again
IDLE = 30 * 60  # nobody at the page for this long, and nothing running: the program closes by itself
NOTES = ".page.json"  # what the person told this page: the names they used, and what to read where it already is


class Refused(Exception):
    def __init__(self, code: int, text: str):
        super().__init__(text)
        self.code, self.text = code, text


class Desk:
    """What the page works on: the person's folder, its library, the commands that run."""

    def __init__(self, root: Path, home: Path):
        self.root, self.home, self.downloads = Path(root), Path(home), Path(home) / "Downloads"
        self.library = Library(self.root)
        self.library.elsewhere = self._places()
        self.jobs = {}
        self.offered = {}  # the exports this program found or received: the only paths the page may ask to read

    def _houses(self) -> dict:
        """Where Hermes and Claude Code live: the same places the commands would use."""
        return {"hermes": Path(os.environ.get("HERMES_HOME") or self.home / ".hermes").expanduser() / "state.db",
                "claude-code": Path(os.environ.get("CLAUDE_CONFIG_DIR") or self.home / ".claude").expanduser() / "projects"}

    def _said(self, path: Path) -> str:
        return f"~/{path.relative_to(self.home)}" if path.is_relative_to(self.home) else str(path)

    def _on_this_computer(self) -> dict:
        """The conversations this computer already holds, and where each program keeps them."""
        places = {**self._houses(), "codex": self.home / ".codex" / "sessions", "gemini-cli": self.home / ".gemini" / "tmp"}
        return {kind: place for kind, place in places.items() if place.exists() and (kind != "claude-code" or self._used(place))}

    def _used(self, projects: Path) -> bool:
        """Whether Claude Code kept anything there itself: the folder SAVESELF makes when it takes conversations there does not count."""
        ours = project_folder(projects.parent, Path(os.path.realpath(self.home / "saved-conversations"))).name
        try:
            return any(p.is_dir() and p.name != ours for p in projects.iterdir())
        except OSError:
            return False

    def _notes(self) -> dict:
        try:
            notes = json.loads((self.root / NOTES).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            notes = {}
        notes = notes if isinstance(notes, dict) else {}
        called = notes.get("called") if isinstance(notes.get("called"), dict) else {}
        return {"called": {str(k): v for k, v in called.items() if isinstance(v, str)}, "claude-code": notes.get("claude-code") is True}

    def _write_notes(self, notes: dict) -> None:
        path = self._private() / NOTES
        with os.fdopen(os.open(f"{path}.new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
            json.dump(notes, out, ensure_ascii=False)
        os.replace(f"{path}.new", path)

    def _places(self) -> dict:
        here = self._on_this_computer()
        return {"claude-code": here["claude-code"]} if "claude-code" in here and self._notes()["claude-code"] else {}

    def name(self, source: str, called: str) -> dict:
        """What the person called the one they talked with. Kept in their folder, and written beside the words."""
        notes = self._notes()
        called = " ".join(called.split())[:80]
        notes["called"].pop(source, None)
        if called:
            notes["called"][source] = called
        self._write_notes(notes)
        return {"called": notes["called"]}

    def _private(self, *parts: str) -> Path:
        path = self.root.joinpath(*parts)
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        return path

    def start(self) -> dict:
        self.library.refresh()
        folder = self._said(self.root)
        read, can = self.library.totals(), gestures.can()
        here = [kind for kind in self._on_this_computer() if kind == "claude-code" or kind in can["read"]]
        goes = {"stay": folder, "files": self._said(self.root / "files"), **{to: self._said(p) for to, p in self._houses().items()}}
        return {"can": can, "names": gestures.NAMES, "folder": folder, "read": read, "here": here, "goes": goes, "mac": sys.platform == "darwin",
                "called": self._notes()["called"]}

    def _offer(self, path: Path, kind: str, size: int, ours: bool = False) -> dict:
        key = secrets.token_hex(8)
        self.offered[key] = {"path": path, "kind": kind, "ours": ours}
        return {"key": key, "kind": kind, "name": path.name, "bytes": size}

    def look(self) -> dict:
        try:
            found = gestures.look_in(self.downloads)
        except PermissionError:
            raise Refused(403, "Your computer did not let this program look in your Downloads. "
                               "Drop the file on the page instead.") from None
        return {"found": [{**self._offer(Path(f["path"]), f["kind"], f["bytes"]), "at": f["at"]} for f in found]}

    def receive(self, stream, size: int, name: str, part_of: str = "") -> dict:
        """A copy of what was dropped: the zip, or, with *part_of*, one file of the folder a computer made of it."""
        if shutil.disk_usage(self._private()).free < size * 2:
            raise Refused(507, "There is not enough room on this disk for a copy of that file.")
        if part_of and not (re.fullmatch(r"[0-9a-f]{16}", part_of) and gestures.is_a_part(name)):
            raise Refused(422, "That file is not a file of conversations.")
        path = self._private(".incoming", part_of) / name if part_of else self._private(".incoming") / f"{secrets.token_hex(8)}.zip"
        left = size
        try:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                while left:
                    piece = stream.read(min(left, 1 << 20))
                    if not piece:
                        raise Refused(400, "The file did not arrive whole. Try once more.")
                    out.write(piece)
                    left -= len(piece)
            if part_of:
                return {"part": True}
            kind = gestures.what_is(path)
            if not kind:
                raise Refused(422, "That file is not an export this program knows. It should be the .zip the site sent, or the folder your computer made of it.")
        except BaseException:
            path.unlink(missing_ok=True)  # our own copy: yours has not moved
            raise
        return {**self._offer(path, kind, size, ours=True), "name": name}

    def gather(self, part_of: str, name: str) -> dict:
        """The parts of a folder have all arrived: it is an export like another."""
        folder = self.root / ".incoming" / part_of
        kind = gestures.what_is(folder) if re.fullmatch(r"[0-9a-f]{16}", part_of) and folder.is_dir() else None
        if not kind:
            shutil.rmtree(folder, ignore_errors=True) if re.fullmatch(r"[0-9a-f]{16}", part_of) else None
            raise Refused(422, "That folder is not an export this program knows. It should hold a file named conversations.json, or several.")
        return {**self._offer(folder, kind, gestures.weight(folder), ours=True), "name": name}

    def _free(self) -> None:
        if any(j.code is None for j in self.jobs.values()):
            raise Refused(409, "Something is still running. Let it finish first.")

    def _keep(self, job) -> dict:
        self.jobs[job.id] = job
        return job.state()

    def _run(self, argv, after=None) -> dict:
        self._free()
        return self._keep(gestures.Job(argv, after))

    def read(self, key: str) -> dict:
        export = self.offered.get(key)
        if not export:
            raise Refused(404, "This program does not know that file any more. Choose it again.")
        kind = export["kind"]
        if kind not in gestures.can()["read"]:
            raise Refused(422, f"This version cannot read {gestures.NAMES.get(kind, kind)} yet.")
        self._private()

        def after(code):
            if export["ours"]:
                # the copy the page received; the person's file has not moved
                shutil.rmtree(export["path"], ignore_errors=True) if export["path"].is_dir() else export["path"].unlink(missing_ok=True)
            self.library.refresh()

        return self._run(["convert", "--from", kind, str(export["path"]), "--out", str(self.root / kind)], after)

    def read_here(self, kind: str) -> dict:
        """The conversations another program keeps on this computer. Its folder is only ever read."""
        folder = self._on_this_computer().get(kind)
        if not folder:
            raise Refused(404, "There is nothing from that program on this computer.")
        self._free()
        self._private()
        out = ["--out", str(self.root / kind)]
        if kind == "hermes":
            return self._run(["leave", "--to", "transcripts", "--from-hermes", "--state-db", str(folder), *out], lambda code: self.library.refresh())
        if kind != "claude-code":
            return self._run(["convert", "--from", kind, str(folder), *out], lambda code: self.library.refresh())
        self._write_notes({**self._notes(), "claude-code": True})
        self.library.elsewhere = self._places()
        return self._keep(gestures.Work(self.library.refresh, "Your Claude Code conversations are read where they are. Nothing was copied or changed."))

    def go(self, to: str, source: str) -> dict:
        if to not in gestures.can()["to"]:
            raise Refused(422, "This version cannot go there yet.")
        if source not in {t["source"] for t in self.library.totals()}:
            raise Refused(404, "There is nothing from there in your folder yet.")
        folder = str(self.library.elsewhere.get(source, self.root / source))
        if to == source:
            raise Refused(422, "They are already there.")
        if to == "hermes":
            return self._run(["import", "--source", folder])
        if to == "files":
            called = self._notes()["called"].get(source, "")
            return self._run(["leave", "--to", "files", "--source", folder, "--out", str(self._private("files") / source),
                              *(["--called", called] if called else [])])
        return self._run(["leave", "--to", to, "--source", folder])

    def open_files(self, source: str) -> dict:
        """The page `leave --to files` wrote, in the browser: it is a file like any other, this program is not in it."""
        if source not in {t["source"] for t in self.library.totals()}:
            raise Refused(404, "There is nothing from there in your folder yet.")
        page = self.root / "files" / source / "index.html"
        if not page.is_file():
            raise Refused(404, "Those pages are not there. Take them there once more.")
        webbrowser.open(page.as_uri())
        return {"open": True}

    def job(self, key: str) -> dict:
        if key not in self.jobs:
            raise Refused(404, "Nothing is running under that name.")
        return self.jobs[key].state()

    def conversation(self, cid: int, start: int) -> dict:
        found = self.library.read(cid, start)
        if not found:
            raise Refused(404, "That conversation is not in your folder.")
        return found


def _number(text: str) -> int:
    return int(text) if text.isascii() and text.isdigit() and len(text) < 12 else 0


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = "saveself", "", "HTTP/1.1"
    timeout = 120

    def log_message(self, *args) -> None:  # an address may hold what a person searched for: nothing is logged
        pass

    def _send(self, code: int, body: bytes, kind: str, close: bool = False) -> None:
        self.send_response(code)
        for name, value in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                            ("Content-Security-Policy", POLICY), ("X-Content-Type-Options", "nosniff"),
                            ("Referrer-Policy", "no-referrer"), ("Cross-Origin-Resource-Policy", "same-origin")):
            self.send_header(name, value)
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, value, close: bool = False) -> None:
        self._send(code, json.dumps(value, ensure_ascii=False).encode("utf-8", "replace"), "application/json; charset=utf-8", close)

    def _here(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _known(self) -> bool:
        origin = self.headers.get("Origin")
        port = self.server.server_address[1]
        return (origin in (None, f"http://127.0.0.1:{port}", f"http://localhost:{port}")
                and hmac.compare_digest((self.headers.get("X-Saveself-Key") or "").encode(), self.server.key.encode()))

    def do_GET(self) -> None:
        self._answer("GET")

    def do_POST(self) -> None:
        self._answer("POST")

    def _answer(self, method: str) -> None:
        url = urlsplit(self.path)
        if not self._here():
            return self._json(403, {"error": "Not here."}, close=True)
        if method == "GET" and url.path in FILES:
            name, kind = FILES[url.path]
            return self._send(200, (STATIC / name).read_bytes(), kind)
        if method == "GET" and url.path in FONTS:
            return self._send(200, FONTS[url.path].read_bytes(), "font/woff2")
        if self._known():
            self.server.seen = time.monotonic()
        else:
            return self._json(403, {"error": "This page has lost its key. Close it, and open SAVESELF again."}, close=True)
        ask = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            self._json(200, self._do(method, url.path, ask))
        except Refused as no:
            self._json(no.code, {"error": no.text}, close=method == "POST")
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as error:  # the name of the error, never its text: it may hold a piece of a chat
            self._json(500, {"error": f"Something went wrong here ({type(error).__name__}). Your files were not changed."}, close=True)

    def _body(self) -> dict:
        size = _number(self.headers.get("Content-Length") or "")
        if size > SMALL:
            raise Refused(413, "That is too much at once.")
        try:
            value = json.loads(self.rfile.read(size) or b"{}")
        except ValueError:
            value = None
        if not isinstance(value, dict):
            raise Refused(400, "That could not be understood.")
        return value

    def _do(self, method: str, path: str, ask: dict):
        desk = self.server.desk
        if method == "GET":
            if path == "/api/here":
                return {"here": True}
            if path == "/api/start":
                return desk.start()
            if path == "/api/job":
                return desk.job(ask.get("id", ""))
            if path == "/api/conversations":
                return {"list": desk.library.conversations(ask.get("source", ""), _number(ask.get("skip", "")))}
            if path == "/api/search":
                return {"found": desk.library.search(ask.get("q", "")[:300])}
            if path == "/api/conversation":
                return desk.conversation(_number(ask.get("id", "")), _number(ask.get("from", "")))
        else:
            if path == "/api/drop":
                size = _number(self.headers.get("Content-Length") or "")
                if not size:
                    raise Refused(400, "That file is empty.")
                return desk.receive(self.rfile, size, ask.get("name", "")[:200], ask.get("of", ""))
            body = self._body()
            if path == "/api/look":
                return desk.look()
            if path == "/api/gather":
                return desk.gather(str(body.get("of", "")), str(body.get("name", ""))[:200])
            if path == "/api/read":
                return desk.read(str(body.get("key", "")))
            if path == "/api/read-here":
                return desk.read_here(str(body.get("kind", "")))
            if path == "/api/name":
                return desk.name(str(body.get("source", "")), str(body.get("called", "")))
            if path == "/api/open-files":
                return desk.open_files(str(body.get("source", "")))
            if path == "/api/go":
                return desk.go(str(body.get("to", "")), str(body.get("source", "")))
            if path == "/api/quit":
                threading.Timer(0.3, self.server.shutdown).start()
                return {"bye": True}
        raise Refused(404, "There is nothing at that address.")


def make_server(root: Path, home: Path, port: int = 0) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.key = secrets.token_urlsafe(24)
    server.seen = time.monotonic()
    server.desk = Desk(root, home)
    return server


def address(server) -> str:
    """The key is after the #: a browser never sends that part anywhere, and it stays out of every log."""
    return f"http://127.0.0.1:{server.server_address[1]}/#{server.key}"


def already_open(root: Path):
    """The address of the page that is open now for this folder, if its program still answers; None otherwise."""
    try:
        known = json.loads((Path(root) / OPEN).read_text(encoding="utf-8"))
        port, key = int(known["port"]), str(known["key"])
        ask = urllib.request.Request(f"http://127.0.0.1:{port}/api/here", headers={"X-Saveself-Key": key})
        direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # this computer, never through a proxy
        with direct.open(ask, timeout=3) as answer:
            return f"http://127.0.0.1:{port}/#{key}" if json.loads(answer.read(200)) == {"here": True} else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _say_where(server) -> None:
    root = server.desk._private()
    with os.fdopen(os.open(root / OPEN, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
        json.dump({"port": server.server_address[1], "key": server.key}, out)


def _close_when_left(server, idle: float) -> None:
    while not server.left.wait(min(idle / 4, 30)):
        busy = any(job.code is None for job in list(server.desk.jobs.values()))
        if busy:
            server.seen = time.monotonic()
        elif time.monotonic() - server.seen > idle:
            print("Nobody has been at the page for a while.", flush=True)
            return server.shutdown()


def serve(root: Path, home: Path, port: int = 0, open_browser: bool = True, idle: float = IDLE) -> int:
    address_now = already_open(root)
    if address_now:
        print(f"SAVESELF is already open. Here is its page:\n\n    {address_now}\n", flush=True)
        if open_browser:
            webbrowser.open(address_now)
        return 0
    server = make_server(root, home, port)
    server.left = threading.Event()
    _say_where(server)
    print("SAVESELF is open in your browser. It sends nothing anywhere.")
    print(f"If no page opened, copy this address into a browser:\n\n    {address(server)}\n")
    print("This window keeps the page open. To type anything else, open a new Terminal window.")
    print("To stop: the Quit button on the page, or Ctrl-C here.", flush=True)
    if open_browser:
        threading.Thread(target=webbrowser.open, args=(address(server),), daemon=True).start()
    threading.Thread(target=_close_when_left, args=(server, idle), daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("", file=sys.stderr)
    finally:
        server.left.set()
        for job in server.desk.jobs.values():
            if job.code is None:
                print("Waiting for the work in progress to finish, so that nothing is left half done.", flush=True)
                job.wait()
        server.server_close()
        server.desk.library.close()
        (Path(root) / OPEN).unlink(missing_ok=True)
    print("Closed. Your folder stays where it is:", root)
    return 0
