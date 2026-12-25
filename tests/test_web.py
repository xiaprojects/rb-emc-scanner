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
"""The web server: who gets in, what a page may do, and what the page says."""

import http.client
import json
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import store

from rbemc import __main__ as cli
from rbemc import web
from rbemc.session import Session

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "rbemc" / "web"
LAN = "192.168.10.1"


@pytest.fixture
def served(lib, power, cfg, tmp_path):
    session = Session(cfg, tmp_path / "session")
    server = web.Server(session, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
    thread.start()
    yield server
    session.close()
    server.shutdown()
    server.server_close()
    thread.join()


def ask(server, path, body=None, host="localhost", method=None, **headers):
    c = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
    headers = {k.replace("_", "-"): v for k, v in headers.items()} | {"Host": host}
    data = None
    if body is not None:
        data = body if isinstance(body, str) else json.dumps(body)
        headers.setdefault("Content-Type", "application/json")
    c.request(method or ("GET" if body is None else "POST"), path, data, headers)
    answer = c.getresponse()
    text = answer.read().decode()
    c.close()
    return answer, text


def events(server, count, **headers):
    c = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
    c.request("GET", "/api/events", headers={"Host": "localhost", **headers})
    answer, out = c.getresponse(), []
    while len(out) < count:
        line = answer.readline().decode()
        if line.startswith("event: "):
            out.append((line[7:].strip(), json.loads(answer.readline().decode()[6:])))
    answer.close()
    c.close()
    return out


# Covers: RBP-006-60
def test_the_page_opens_on_this_computer_without_a_code(served):
    for path, kind in (("/", "text/html"), ("/app.js", "text/javascript"),
                       ("/style.css", "text/css")):
        answer, text = ask(served, path)
        assert answer.status == 200 and answer.getheader("Content-Type").startswith(kind) and text
        assert "default-src 'self'" in answer.getheader("Content-Security-Policy")


# Covers: RBP-006-60
@pytest.mark.parametrize("path", ["/api/events", "/api/report", "/report.html", "/app.js"])
def test_another_computer_needs_the_code(served, path):
    # Also what a foreign site gets that made its own name point to this computer.
    for host in (LAN, "evil.example", "", "localhost.evil.example"):
        assert ask(served, path, host=host)[0].status == 403
    assert ask(served, "/api/stop", {}, host=LAN)[0].status == 403
    assert "Type the code" in ask(served, "/", host=LAN)[1]


# Covers: RBP-006-60
def test_the_code_lets_another_computer_in(served):
    answer, _ = ask(served, f"/?code={served.code}", host=LAN)
    cookie = answer.getheader("Set-Cookie")
    assert answer.status == 303 and answer.getheader("Location") == "/"
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and served.code not in cookie
    mine = cookie.split(";")[0]
    assert ask(served, "/", host=LAN, Cookie=mine)[0].status == 200
    assert ask(served, "/api/stop", {}, host=LAN, Cookie=mine)[0].status == 200
    assert ask(served, "/", host=LAN, Cookie="rbemc=x")[0].status == 403


# Covers: RBP-006-60
def test_the_code_cannot_be_guessed_one_by_one(served):
    wrong = "000000" if served.code != "000000" else "111111"
    for _ in range(20):
        assert "wrong" in ask(served, f"/?code={wrong}", host=LAN)[1].lower()
    answer, text = ask(served, f"/?code={served.code}", host=LAN)
    assert answer.status == 403 and "Too many" in text
    assert ask(served, "/")[0].status == 200            # this computer still gets in


# Covers: RBP-006-60
def test_a_foreign_page_cannot_command_the_scanner(served):
    good = {"band": 1}
    assert ask(served, "/api/open", good, Origin="http://evil.example")[0].status == 403
    assert ask(served, "/api/open", good, Origin="null")[0].status == 403
    assert ask(served, "/api/open", good, Content_Type="text/plain")[0].status == 403
    assert ask(served, "/api/open")[0].status == 404    # a command is never a GET
    assert served.session.state()["mode"] == "idle"
    port = served.server_address[1]
    assert ask(served, "/api/open", good, host=f"localhost:{port}",
               Origin=f"http://localhost:{port}")[0].status == 200


def test_bad_requests_are_answered(served):
    for path, body, status in (("/api/open", {}, 400), ("/api/open", {"band": 99}, 400),
                               ("/api/open", "[1]", 400), ("/api/open", "{", 400),
                               ("/api/nothing", {}, 400), ("/api/spot", {"text": "x"}, 409),
                               ("/api/mark", {"text": "y" * 5000}, 400),
                               ("/api/scan", {"label": "../x"}, 400)):
        answer, text = ask(served, path, body)
        assert (path, answer.status) == (path, status) and json.loads(text)["error"]
    for path in ("/../config.py", "/data/config.json", "/%2e%2e/scan.py", "/app.js/"):
        assert ask(served, path)[0].status == 404


# Covers: RBP-006-10
def test_a_page_gets_the_state_and_then_the_seconds(served):
    assert ask(served, "/api/open", {"band": 1})[0].status == 200
    got = events(served, 8)
    assert [name for name, _ in got[:2]] == ["state", "history"]
    assert any(name == "second" and data["now"] for name, data in got)


# Covers: RBP-006-70
def test_a_closed_page_is_noticed(served):
    events(served, 2)
    end = time.monotonic() + 8
    while served.session._pages and time.monotonic() < end:
        time.sleep(0.05)
    assert not served.session._pages


# Covers: RBP-006-40
def test_the_report_and_its_files(served, make_scan, tmp_path):
    answer, text = ask(served, "/api/report")
    assert answer.status == 409 and "two scans with everything off" in json.loads(text)["error"]
    folder = served.session.folder
    folder.mkdir()
    for s in (make_scan("off-1"), make_scan("off-2"),
              make_scan("x", device="<b>lamp</b>", lines=[(121.5, 18)]), make_scan("off-3")):
        store(s, folder)
    data = json.loads(ask(served, "/api/report")[1])
    assert data["worst"]["band"] == "Radio" and data["limits"] and len(data["rows"]) == 8
    for name in ("report.html", "report.csv", "report.json"):
        answer, text = ask(served, f"/{name}")
        assert name in answer.getheader("Content-Disposition")
        assert text == (folder / name).read_text()
    assert "<b>lamp" not in ask(served, "/report.html")[1]


# Covers: RBP-006-50
def test_the_page_says_what_it_is_not():
    page = " ".join((WEB / "index.html").read_text().split())
    code = (WEB / "app.js").read_text()
    for words in ("Levels are relative", "not a field strength", "one band at a time",
                  "the others are not being received", "not proof that there is none"):
        assert words in page
    assert "This is not proof that there is none" in code
    for text in (page, code):
        assert not re.search(r"dB.?[uµ]V|dBm|complian|\bpass(ed|es)?\b|certif", text, re.I)


# Covers: RBP-006-60
def test_the_page_loads_nothing_from_elsewhere():
    for path in WEB.iterdir():
        text = re.sub(r"https://www\.gnu\.org/licenses/", "", path.read_text())
        assert not re.search(r"https?://|url\(|@import|innerHTML", text), path


JS = """
const vm = require("vm"), fs = require("fs"); let now = 0;
const c = vm.createContext({document: {addEventListener() {}}, performance: {now: () => now}});
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), c);
const run = (code) => vm.runInContext(code, c), why = () => (run("trouble()") || ["value"])[0];
const out = {};
run(`connected = true; heard = 0; seconds = [{t: 1, now: [1], added: [1], peaks: []}];
state = {mode: "live", live: {status: "running", taking: null, overloaded_mhz: null},
         reference: {smallest_db: 2}}`);
out.fresh = why(); now = 2900; out.at29 = why(); now = 3000; out.at30 = why(); now = 0;
run("connected = false"); out.gone = why(); run("connected = true");
run("state.live.overloaded_mhz = 98.1"); out.overload = why();
run("state.live.overloaded_mhz = null");
run("seconds.push({t: 2, lost: 'x'})"); out.lost = why(); run("seconds.pop()");
run("state.reference = null"); out.none = why();
run("state.reference = {}; delete seconds[0].peaks"); out.taken = why();
run("state.mode = 'idle'; state.message = 'unplugged'"); out.idle = why();
console.log(JSON.stringify(out));
"""


# Covers: RBP-006-30
@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_page_shows_no_value_that_is_old_lost_or_overloaded():
    out = subprocess.run(["node", "-e", JS, str(WEB / "app.js")], capture_output=True, text=True,
                         check=True).stdout
    assert json.loads(out) == {
        "fresh": "value", "at29": "value", "at30": "No data", "gone": "No connection",
        "overload": "Overloaded", "lost": "Lost", "none": "No reference",
        "taken": "Reference taken", "idle": "Not receiving"}


# Covers: RBP-006-60
# Covers: RBP-006-70
def test_the_command_listens_on_the_network_and_ends_on_a_signal(tmp_path):
    process = subprocess.Popen([sys.executable, "-m", "rbemc", "web", "--port", "0", "--dir",
                                str(tmp_path / "s")], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        text = ""
        while "Ctrl-C" not in text:
            line = process.stdout.readline()
            assert line, text
            text += line
        assert re.search(r"http://localhost:\d+/\n", text) and re.search(r"is \d{6}\.", text)
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=10) == 143
    finally:
        process.kill()
        process.stdout.close()


def test_a_port_in_use_is_said(tmp_path, capsys):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        assert cli.main(["web", "--host", "127.0.0.1", "--port", str(port),
                         "--dir", str(tmp_path)]) == 1
    assert "another --port" in capsys.readouterr().out
