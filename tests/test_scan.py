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

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from rbemc import scan, scanfile, sdr
from rbemc.compare import compare
from rbemc.sdr import SdrError


def quiet(_text):
    pass


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


# Covers: RBP-004-10
def test_a_scan_covers_1_ghz_1090_and_gps(lib, power, cfg, tmp_path):
    s = scanfile.load(scan.run_scan(cfg, "off-1", tmp_path, say=quiet))
    mhz = s.freq / 1e6
    assert mhz[0] == pytest.approx(24, abs=0.02)
    for wanted in (121.5, 999.9, 1090, 1575.42):
        assert abs(mhz - wanted).min() < 0.02
    assert not ((mhz > 1000.1) & (mhz < 1084.9)).any()
    assert s.db.max() < 0          # the repeated last value of each row was dropped


# Covers: RBP-004-10
def test_a_limited_tuner_is_scanned_only_where_it_reaches(lib, power, cfg, tmp_path):
    lib.tuner, lib.gains = 2, [-99, -40, 71, 179, 192]          # FC0012
    paths = [scan.run_scan(cfg, n, tmp_path, say=quiet) for n in ("off-1", "off-2", "x")]
    scans = [scanfile.load(p) for p in paths]
    assert scans[0].freq.max() < 948.1e6
    assert scans[0].meta["gain_db"] == 19.2
    c = compare(scans)
    assert {b.name: b.scanned for b in c.bands}["GPS L1"] == "no"
    assert any(g.low_mhz < 948.1 < g.high_mhz for g in c.gaps)


def test_ranges_of_the_tuners():
    wanted = [(0.5, 1000), (1085, 1095), (1560, 1590)]
    assert sdr.usable_ranges(wanted, "R820T")[0] == (24, 1000)
    assert sdr.usable_ranges(wanted, "R828D", blog_v4=True)[0] == (0.5, 1000)
    assert sdr.usable_ranges(wanted, "FC2580") == [(146, 308), (438, 924)]
    assert sdr.usable_ranges(wanted, "unknown") == []


def test_gain_is_fixed_and_the_tuners_own(lib, power, cfg, tmp_path):
    cfg["sdr"]["gain_db"] = 30
    path = scan.run_scan(cfg, "off-1", tmp_path, say=quiet)
    assert scanfile.load(path).meta["gain_db"] == 32.8
    assert all(c[c.index("-g") + 1] == "32.8" for c in power.calls())


def test_the_gain_rtl_power_takes_as_automatic_is_refused(lib, power, cfg, tmp_path):
    lib.gains = [-100]
    with pytest.raises(SdrError, match="automatic"):
        scan.run_scan(cfg, "off-1", tmp_path, say=quiet)
    lib.gains = []
    with pytest.raises(SdrError, match="gain"):
        scan.run_scan(cfg, "off-1", tmp_path, say=quiet)


# Covers: RBP-004-10
@pytest.mark.parametrize("mode, reason", [
    ("dropped", "lost"), ("unlocked", "lock"), ("nogain", "gain"), ("short", "incomplete")])
def test_a_bad_chunk_is_left_out_and_stated(lib, power, cfg, tmp_path, mode, reason):
    power.set(mode, from_mhz=1500)
    s = scanfile.load(scan.run_scan(cfg, "off-1", tmp_path, say=quiet))
    assert s.freq.max() < 1100e6
    (failed,) = s.meta["failed"]
    assert failed["low_mhz"] == 1560 and reason in failed["reason"]


def test_a_chunk_that_fails_once_is_tried_again(lib, power, cfg, tmp_path):
    power.set("once", from_mhz=1500)
    s = scanfile.load(scan.run_scan(cfg, "off-1", tmp_path, say=quiet))
    assert s.meta["failed"] == [] and s.freq.max() > 1580e6


@pytest.mark.parametrize("mode", ["busy", "dropped", "garbage"])
def test_a_failed_scan_leaves_no_file(lib, power, cfg, tmp_path, mode):
    power.set(mode)
    with pytest.raises(SdrError):
        scan.run_scan(cfg, "off-1", tmp_path, say=quiet)
    assert not list(tmp_path.glob("*.json*"))


# Covers: RBP-004-60
def test_the_receiver_is_freed_after_a_scan_and_after_an_error(lib, power, cfg, tmp_path):
    scan.run_scan(cfg, "off-1", tmp_path, say=quiet)
    assert lib.opened == lib.closed == 2
    lib.read_rc = -5                    # the clipping check fails: warned, not fatal
    said = []
    path = scan.run_scan(cfg, "off-2", tmp_path, say=said.append)
    assert scanfile.load(path).meta["clipping"] is None
    assert any("clipping could not be checked" in s for s in said)
    power.set("busy")
    with pytest.raises(SdrError):
        scan.run_scan(cfg, "off-3", tmp_path, say=quiet)
    assert lib.opened == lib.closed


# Covers: RBP-004-60
def test_a_hanging_rtl_power_is_stopped(power):
    power.set("hang")
    with pytest.raises(SdrError, match="no result"):
        scan._run([str(power.path), "-f", "1:2:3"], timeout=1)
    assert not alive(power.pid())


# Covers: RBP-004-60
def test_rtl_power_does_not_outlive_a_terminated_rbemc(power):
    power.set("hang")
    code = ("import signal; from rbemc import __main__ as m, scan\n"
            "signal.signal(signal.SIGTERM, m._on_sigterm)\n"
            f"scan._run([{str(power.path)!r}, '-f', '1:2:3'], timeout=60)")
    parent = subprocess.Popen([sys.executable, "-c", code],
                              cwd=Path(__file__).resolve().parents[1])
    deadline = time.monotonic() + 20
    while not ((power.folder / "pid").exists() and (power.folder / "pid").read_text()):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    parent.send_signal(signal.SIGTERM)
    assert parent.wait(timeout=20) == 143
    assert not alive(power.pid())


# Covers: RBP-004-60
def test_only_receiving_commands_are_used(lib, power, cfg, tmp_path):
    scan.run_scan(cfg, "off-1", tmp_path, say=quiet)
    for call in power.calls():
        assert {a for a in call if a[0] == "-"} == {"-d", "-g", "-f", "-i", "-1", "-w", "-c"}
    assert not [n for n in sdr.SIGNATURES if "bias" in n or "write" in n or "gpio" in n]


def test_clipping_is_found(lib, power, cfg, tmp_path):
    lib.sample = 255
    said = []
    path = scan.run_scan(cfg, "off-1", tmp_path, say=said.append)
    assert scanfile.load(path).meta["clipping"]["overloaded"]
    assert any("overloaded" in s for s in said)


# Covers: RBP-004-50
def test_a_scan_needs_an_antenna_name(lib, power, cfg, tmp_path):
    cfg["scan"]["antenna"] = " "
    with pytest.raises(SdrError, match="antenna"):
        scan.run_scan(cfg, "off-1", tmp_path, say=quiet)
    path = scan.run_scan(cfg, "load-1", tmp_path, say=quiet)
    assert scanfile.load(path).meta["antenna"] == "50 ohm load"


def test_an_existing_scan_is_not_replaced(lib, power, cfg, tmp_path):
    scan.run_scan(cfg, "off-1", tmp_path, say=quiet)
    with pytest.raises(scanfile.ScanFileError, match="exists"):
        scan.run_scan(cfg, "off-1", tmp_path, say=quiet)
    scan.run_scan(cfg, "off-1", tmp_path, overwrite=True, say=quiet)


def test_missing_rtl_power_says_what_to_install(lib, cfg, tmp_path):
    cfg["scan"]["rtl_power"] = str(tmp_path / "none")
    with pytest.raises(SdrError, match="apt install rtl-sdr"):
        scan.run_scan(cfg, "off-1", tmp_path, say=quiet)


def test_choice_of_the_receiver(cfg):
    choose = cfg["sdr"]
    with pytest.raises(SdrError, match="no RTL-SDR receiver"):
        sdr.resolve_device(choose, [])
    assert sdr.resolve_device(choose, ["A"]) == (0, "")
    assert "set device_serial" in sdr.resolve_device(choose, ["A", "B"])[1]
    choose["device_serial"] = "B"
    assert sdr.resolve_device(choose, ["A", "B"]) == (1, "")
    with pytest.raises(SdrError, match="no RTL-SDR with serial"):
        sdr.resolve_device(choose, ["A"])
    with pytest.raises(SdrError, match="share"):
        sdr.resolve_device(choose, ["B", "B"])


def test_a_busy_receiver_and_an_unknown_tuner_are_errors(lib, power, cfg, tmp_path):
    lib.open_rc = -6
    with pytest.raises(SdrError, match="another program"):
        scan.run_scan(cfg, "off-1", tmp_path, say=quiet)
    lib.open_rc, lib.tuner = 0, 0
    with pytest.raises(SdrError, match="tuner"):
        scan.run_scan(cfg, "off-1", tmp_path, say=quiet)


def test_a_v4_needs_the_drivers_of_its_vendor(lib, power, cfg, tmp_path, monkeypatch):
    lib.devices, lib.tuner = [("Generic", "RTLSDRBlog", "Blog V4", "A1")], 6
    monkeypatch.setattr(sdr, "driver_knows_v4", lambda: False)
    with pytest.raises(SdrError, match="V4"):
        scan.run_scan(cfg, "off-1", tmp_path, say=quiet)
    monkeypatch.setattr(sdr, "driver_knows_v4", lambda: True)
    s = scanfile.load(scan.run_scan(cfg, "off-1", tmp_path, say=quiet))
    assert s.freq.min() < 0.6e6


@pytest.mark.librtlsdr
def test_the_binding_matches_the_real_library():
    try:
        sdr._load()
    except SdrError as e:
        pytest.skip(str(e))
    assert isinstance(sdr.list_devices(), list)
