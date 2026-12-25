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

import json
import re
import socket
from pathlib import Path

import pytest
from conftest import store

from rbemc import __main__ as cli
from rbemc import __version__, config, scanfile
from rbemc.guide import run_guide
from rbemc.sdr import SdrError

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*_args, **_kw):
        raise AssertionError("network used")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture
def user_config(cfg, tmp_path):
    path = tmp_path / "mine.json"
    path.write_text(json.dumps({"scan": {k: cfg["scan"][k] for k in ("rtl_power",
                                                                     "integration_s")}}))
    return path


# Covers: RBP-004-60
def test_scan_and_compare_offline(lib, power, user_config, tmp_path, no_network, capsys):
    for label in ("off-1", "off-2", "display", "off-3"):
        assert cli.main(["scan", "--label", label, "--dir", str(tmp_path), "--antenna", "whip",
                         "--config", str(user_config)]) == 0
    assert cli.main(["compare", "--dir", str(tmp_path)]) == 0
    assert (tmp_path / "report.html").exists()
    assert "NOT scanned" in capsys.readouterr().out


# Covers: RBP-004-20
def test_compare_by_label_names_the_noisy_device(make_scan, tmp_path, capsys):
    for s in (make_scan("off-1"), make_scan("off-2"), make_scan("radio"),
              make_scan("display", lines=[(121.5, 18)])):
        store(s, tmp_path)
    assert cli.main(["compare", "off-1", "off-2", "radio", "display",
                     "--dir", str(tmp_path)]) == 0
    assert "1. display adds" in capsys.readouterr().out


# Covers: RBP-004-50
def test_a_refused_comparison_writes_no_report(make_scan, tmp_path, capsys):
    for s in (make_scan("off-1"), make_scan("off-2"), make_scan("x", gain_db=1.0)):
        store(s, tmp_path)
    assert cli.main(["compare", "--dir", str(tmp_path)]) == 1
    assert "different gain" in capsys.readouterr().err
    assert not list(tmp_path.glob("report.*"))


def test_spurs_command(make_scan, tmp_path, capsys):
    store(make_scan("load-1", stations=(), lines=[(125, 15)]), tmp_path)
    store(make_scan("off-1"), tmp_path)
    assert cli.main(["spurs", "load-1", "--dir", str(tmp_path)]) == 0
    assert re.search(r"1 line.*\n +(124\.99|125\.0)", capsys.readouterr().out)
    assert cli.main(["spurs", "off-1", "--dir", str(tmp_path)]) == 1


def test_errors_have_their_own_exit_codes(lib, tmp_path, capsys):
    lib.devices = []
    assert cli.main(["scan", "--label", "off-1", "--antenna", "a", "--dir", str(tmp_path)]) == 3
    assert cli.main(["devices"]) == 1
    assert cli.main(["scan", "--label", "off-1", "--gain", "-10"]) == 2
    assert cli.main(["compare", "nothing", "--dir", str(tmp_path)]) == 1


# -- the guide -------------------------------------------------------------- #

def guided(answers, scan):
    compared = []
    replies = iter(answers)

    def compare(paths):
        compared.extend(paths)
        return 0
    code = run_guide(scan, compare, ask=lambda _q: next(replies), say=lambda _t: None)
    return code, compared


def test_the_guide_follows_the_procedure():
    made = []

    def scan(label, device=None):
        made.append((label, device))
        return Path(label)
    code, compared = guided(["Display supply", "GPS-2", "display  supply", "", "y", *[""] * 8],
                            scan)
    assert code == 0
    assert made == [("load-1", None), ("off-1", None), ("off-2", None),
                    ("display-supply", "Display supply"), ("gps-2", "GPS-2"),
                    ("display-supply-2", "display  supply"),
                    ("all-together", "all together"), ("off-3", None)]
    assert [p.name for p in compared] == [label for label, _ in made]


def test_the_guide_repeats_a_failed_scan():
    fail = [True]

    def scan(label, device=None):
        if fail.pop() if fail else False:
            raise SdrError("unplugged")
        return Path(label)
    code, compared = guided(["Off switch", "", "n", "", "y", "", ""], scan)
    assert code == 0
    assert [p.name for p in compared] == ["off-1", "off-2", "device-off-switch", "off-3"]


# -- files, configuration, packaging ---------------------------------------- #

@pytest.mark.parametrize("label, expected", [
    ("off-1", ("off", "")), ("OFF", ("off", "")), ("load-1", ("load", "")),
    ("display-2", ("device", "display")), ("office-light", ("device", "office-light"))])
def test_labels(label, expected):
    assert scanfile.classify(label) == expected


@pytest.mark.parametrize("label", ["", "../x", "a/b", ".hidden", "a b"])
def test_bad_labels(label):
    with pytest.raises(scanfile.ScanFileError):
        scanfile.classify(label)


def test_an_off_label_cannot_name_a_device():
    with pytest.raises(scanfile.ScanFileError):
        scanfile.classify("off-1", "radio")


@pytest.mark.parametrize("damage", [
    lambda d: d.pop("gain_db"), lambda d: d.update(format=2), lambda d: d.update(hops=[]),
    lambda d: d.update(hops=[{"low_hz": 1}]), lambda d: d.update(antenna=None)])
def test_damaged_scan_files_are_refused(make_scan, tmp_path, damage):
    path = store(make_scan("off-1"), tmp_path)
    data = json.loads(path.read_text())
    damage(data)
    path.write_text(json.dumps(data))
    with pytest.raises(scanfile.ScanFileError):
        scanfile.load(path)


def test_a_level_that_is_not_a_number_is_absent(make_scan, tmp_path):
    s = make_scan("off-1")
    s.db[5] = float("-inf")
    back = scanfile.load(store(s, tmp_path))
    assert back.freq.size == s.freq.size - 1


@pytest.mark.parametrize("text", [
    "{", "[]", '{"scan": {"gian_db": 3}}', '{"sdr": {"gain_db": "auto"}}',
    '{"scan": {"ranges_mhz": [[100, 200], [150, 300]]}}'])
def test_bad_configuration_is_refused(tmp_path, text):
    path = tmp_path / "c.json"
    path.write_text(text)
    with pytest.raises(config.ConfigError):
        config.load(path)


def test_every_source_file_has_the_licence_header():
    for path in [*(ROOT / "rbemc").glob("*.py"), *(ROOT / "tests").glob("*.py")]:
        text = path.read_text()
        assert text.startswith("# This file is part of RB.") and "Affero" in text[:700], path
    for path in (ROOT / "rbemc" / "web").iterdir():
        assert "Affero" in path.read_text()[:800], path


def test_versions_and_requirements_agree():
    project = (ROOT / "pyproject.toml").read_text()
    assert f'version = "{__version__}"' in project
    for package in ("numpy", "jsonschema"):
        assert package in project and package in (ROOT / "requirements.txt").read_text()
