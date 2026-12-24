# This file is part of RB.
#
# Copyright (C) 2026 XIAPROJECTS SRL
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, version 3.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
"""`rbemc web`: the page, on the local IP network. Standard library only, no internet.

Access. This computer needs no code. Every other one needs the code that is printed at the start: it
is in the printed address, and becomes a cookie. A page of another site cannot command the scanner:
a command must be JSON and, if the browser names an origin, come from this page. A request that only
claims to be local by its name (DNS rebinding) needs the code as well. The traffic is not encrypted.
"""

from __future__ import annotations

import fcntl
import hmac
import ipaddress
import json
import queue
import secrets
import socket
import struct
import sys
import threading
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from rbemc import __version__, report
from rbemc.compare import CompareError
from rbemc.scanfile import ScanFileError
from rbemc.session import Busy, Session

__all__ = ["PORT", "Server", "addresses", "serve"]

PORT = 8092                         # rb-llm has 8091
_PAGES = Path(__file__).resolve().parent / "web"
_FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}
_REPORTS = {"/report.html": (report.as_html, "text/html"),
            "/report.csv": (report.as_csv, "text/csv"),
            "/report.json": (report.as_json, "application/json")}
_MAX_BODY = 4096
_MAX_WRONG = 20                     # wrong codes, then only this computer gets in
_COOKIE = "rbemc"
_LOGIN = """<!DOCTYPE html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>RB EMC scanner</title>
<link rel=stylesheet href=/style.css>
<main class=login><h1>RB EMC scanner</h1><p>{}</p>
<form action=/ method=get><label for=code>Code</label>
<input id=code name=code inputmode=numeric autocomplete=off autofocus required>
<button class=primary>Open</button></form></main></html>"""


def addresses() -> list[str]:
    """The IPv4 addresses of this computer on its networks, without asking any of them."""
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for _, name in socket.if_nameindex():
            try:
                raw = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))
            except OSError:                     # SIOCGIFADDR: this one has no address
                continue
            address = socket.inet_ntoa(raw[20:24])
            if not ipaddress.ip_address(address).is_loopback:
                found.append(address)
    return found


def _is_loopback(host: str) -> bool:
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, session: Session, host: str = "0.0.0.0", port: int = PORT):
        self.session = session
        self.code = f"{secrets.randbelow(10**6):06d}"
        self.cookie = secrets.token_urlsafe(24)
        self._wrong = 0
        self._lock = threading.Lock()
        super().__init__((host, port), _Handler)

    def try_code(self, code: str) -> bool:
        with self._lock:
            if self._wrong >= _MAX_WRONG:
                return False
            if hmac.compare_digest(code.encode(), self.code.encode()):
                return True
            self._wrong += 1
            return False

    @property
    def locked(self) -> bool:
        return self._wrong >= _MAX_WRONG

    def handle_error(self, request, client_address) -> None:
        if not isinstance(sys.exc_info()[1], OSError):      # a closed page is no error
            super().handle_error(request, client_address)


class _Handler(BaseHTTPRequestHandler):
    server: Server
    server_version = "rbemc"
    sys_version = ""
    timeout = 20                    # a page that takes nothing for this long is gone

    def log_message(self, *_args) -> None:
        pass

    # -- answers -------------------------------------------------------------- #

    def _head(self, status: int, kind: str, length: int | None, **more: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for name, value in more.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()

    def _answer(self, status: int, body: str, kind: str = "application/json",
                **more: str) -> None:
        data = body.encode()
        more.setdefault("Content_Security_Policy",
                        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self._head(status, kind, len(data), **more)
        if self.command != "HEAD":
            self.wfile.write(data)

    def _error(self, status: int, message: str) -> None:
        self._answer(status, json.dumps({"error": message}))

    # -- who is asking -------------------------------------------------------- #

    def _local(self) -> bool:
        try:
            name = urlsplit(f"//{self.headers.get('Host', '')}").hostname or ""
        except ValueError:
            return False
        return _is_loopback(self.client_address[0]) and _is_loopback(name)

    def _allowed(self) -> bool:
        if self._local():
            return True
        try:
            morsel = SimpleCookie(self.headers.get("Cookie", "")).get(_COOKIE)
        except CookieError:
            return False
        return morsel is not None and hmac.compare_digest(morsel.value.encode(),
                                                          self.server.cookie.encode())

    # -- requests ------------------------------------------------------------- #

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        code = parse_qs(url.query).get("code", [""])[0]
        if url.path == "/" and code:
            if self.server.try_code(code):
                self._head(HTTPStatus.SEE_OTHER, "text/plain", 0, Location="/", Set_Cookie=(
                    f"{_COOKIE}={self.server.cookie}; HttpOnly; SameSite=Strict; Path=/"))
                return
            if not self._allowed():
                self._login("That code is wrong." if not self.server.locked else
                            "Too many wrong codes. Start rbemc web again for a new one.")
                return
        if url.path == "/style.css":                # the page for the code uses it too
            self._file(url.path)
        elif not self._allowed():
            if url.path == "/":
                self._login("Type the code that rbemc web printed in the terminal.")
            else:
                self._error(HTTPStatus.FORBIDDEN, "the code is missing")
        elif url.path in _FILES:
            self._file(url.path)
        elif url.path == "/api/events":
            self._events()
        elif url.path == "/api/report":
            self._report()
        elif url.path in _REPORTS:
            self._download(url.path)
        else:
            self._error(HTTPStatus.NOT_FOUND, "no such page")

    def _login(self, text: str) -> None:
        self._answer(HTTPStatus.FORBIDDEN, _LOGIN.format(text), "text/html")

    def _file(self, path: str) -> None:
        name, kind = _FILES[path]
        self._answer(HTTPStatus.OK, (_PAGES / name).read_text(encoding="utf-8"), kind)

    def _events(self) -> None:
        """Server-Sent Events until the page is closed. The empty line each second finds that
        out, so that a closed page does not keep the receiver busy."""
        session, q = self.server.session, self.server.session.join()
        try:
            self._head(HTTPStatus.OK, "text/event-stream", None, Connection="close")
            while True:
                try:
                    event, data = q.get(timeout=1)
                except queue.Empty:
                    self.wfile.write(b":\n\n")
                    continue
                if event == "end":
                    return
                self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())
        except OSError:
            return
        finally:
            session.leave(q)

    def _report(self) -> None:
        try:
            c = self.server.session.result()
        except (CompareError, ScanFileError) as e:
            self._error(HTTPStatus.CONFLICT, str(e))
            return
        worst = c.worst[0] if c.worst else None
        self._answer(HTTPStatus.OK, json.dumps({
            "devices": c.devices, "rows": report.as_table(c), "warnings": c.warnings,
            "gaps": report.gap_lines(c), "advice": report.advice(c), "limits": report.LIMITS,
            "nothing": report.NOTHING, "findings": len(c.findings),
            "worst": None if worst is None else {
                "device": worst.device, "increase_db": worst.increase_db, "band": worst.band}}))

    def _download(self, path: str) -> None:
        try:
            c = self.server.session.result()
        except (CompareError, ScanFileError) as e:
            self._error(HTTPStatus.CONFLICT, str(e))
            return
        render, kind = _REPORTS[path]
        self._answer(HTTPStatus.OK, render(c), kind,
                     Content_Disposition=f'attachment; filename="{path[1:]}"')

    def do_POST(self) -> None:
        origin = self.headers.get("Origin")
        if not self._allowed():
            self._error(HTTPStatus.FORBIDDEN, "the code is missing")
            return
        if (self.headers.get("Content-Type", "").split(";")[0] != "application/json"
                or (origin and urlsplit(origin).netloc != self.headers.get("Host"))):
            self._error(HTTPStatus.FORBIDDEN, "not from this page")
            return
        try:
            size = int(self.headers.get("Content-Length", ""))
            if not 0 < size <= _MAX_BODY:
                raise ValueError("too long, or empty")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("not an object")
            self._command(urlsplit(self.path).path, body)
        except Busy as e:
            self._error(HTTPStatus.CONFLICT, str(e))
        except KeyError as e:
            self._error(HTTPStatus.BAD_REQUEST, f"{e.args[0]} is missing")
        except ValueError as e:
            self._error(HTTPStatus.BAD_REQUEST, str(e))
        else:
            self._answer(HTTPStatus.OK, "{}")

    def _command(self, path: str, body: dict) -> None:
        s = self.server.session
        commands = {
            "/api/open": lambda: s.open(body["band"]),
            "/api/reference": s.take_reference,
            "/api/stop": s.stop,
            "/api/gain": lambda: s.set_gain(body["gain_db"]),
            "/api/mark": lambda: s.mark(body["text"]),
            "/api/watch": lambda: s.watch(body["mhz"]),
            "/api/spot": lambda: s.spot(body["text"]),
            "/api/spots/clear": s.clear_spots,
            "/api/antenna": lambda: s.set_antenna(body["text"]),
            "/api/load": lambda: s.set_load(body["load"]),
            "/api/device/add": lambda: s.add_device(body["name"]),
            "/api/device/remove": lambda: s.remove_device(body["name"]),
            "/api/scan": lambda: s.scan(body["label"], again=body.get("again") is True),
        }
        if path not in commands:
            raise ValueError("no such command")
        commands[path]()


def serve(session: Session, host: str, port: int) -> int:
    try:
        server = Server(session, host, port)
    except OSError as e:
        print(f"cannot listen on {host}:{port} ({e.strerror}): choose another --port")
        return 1
    port = server.server_address[1]
    print(f"rb-emc-scanner {__version__}. It only receives. Scans go to {session.folder}\n")
    if host == "0.0.0.0" or _is_loopback(host):
        print(f"  On this computer   http://localhost:{port}/")
    for address in addresses() if host == "0.0.0.0" else [] if _is_loopback(host) else [host]:
        print(f"  On the network     http://{address}:{port}/?code={server.code}")
    if not _is_loopback(host):
        print(f"\nThe code of this session is {server.code}. The connection is not encrypted.")
    print("Press Ctrl-C to end.", flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        session.close()             # first the receiver, whatever the pages do
        server.server_close()
    return 0
