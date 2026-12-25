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
"""The live view and its session, with a fake receiver that streams."""

import json
import os
import shutil
import threading
import time

import numpy as np
import pytest
from conftest import STEP, store

from rbemc import __main__ as cli
from rbemc import live, report, scanfile, session
from rbemc.bands import BANDS
from rbemc.compare import compare
from rbemc.scan import ScanStopped, prepare, run_scan
from rbemc.sdr import SdrError
from rbemc.session import Busy, Session
from rbemc.stream import Stream

GPS, RADIO = 0, 1


def until(check, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := check():
            return found
        time.sleep(0.01)
    raise AssertionError("it did not happen in time")


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.fixture
def made(lib, power, cfg, tmp_path):
    s = Session(cfg, tmp_path / "session")
    s.page = s.join()
    yield s
    s.close()


def last(s):
    with s._lock:
        return dict(s._history[-1]) if s._history else {}


def with_reference(s, band=RADIO):
    s.open(band, take=True)
    until(lambda: "added" in last(s))
    return s


# -- the calculation -------------------------------------------------------- #

def levels(rng, freq, *added):
    db = -60 + rng.normal(0, 0.2, freq.size)
    for lo, hi, more in added:
        db[(freq >= lo * 1e6) & (freq <= hi * 1e6)] += more
    return db


@pytest.fixture
def radio():
    rng = np.random.default_rng(1)
    freq = np.arange(118e6, 137e6, STEP)
    ref = live.make_reference(freq, [levels(rng, freq) for _ in range(live.SECONDS)])

    def found(*added):
        db = levels(rng, freq, *added)
        return live.peaks(ref, live.above(ref, freq, db), BANDS[RADIO])
    return found


# Covers: RBP-006-10
def test_a_line_and_wide_noise_are_told_apart(radio):
    line, wide = radio((121.49, 121.52, 18), (125, 131, 5))
    assert (line.shape, line.emergency) == ("line", True)
    assert line.increase_db == pytest.approx(18, abs=1) and abs(line.peak_mhz - 121.5) < 0.03
    assert wide.shape == "wide" and wide.increase_db == pytest.approx(5, abs=0.3)
    assert (wide.low_mhz, wide.high_mhz) == (pytest.approx(125, abs=0.1),
                                             pytest.approx(131, abs=0.1))


# Covers: RBP-006-10
def test_nothing_new_shows_nothing(radio):
    assert not any(radio() for _ in range(60))
    assert radio((118, 137, 1.0)) == []         # a small drift of the receiver


def test_a_station_heard_during_the_reference_is_not_a_device():
    rng = np.random.default_rng(2)
    freq = np.arange(118e6, 137e6, STEP)
    talk = (127.0, 127.02, 25)
    ref = live.make_reference(freq, [levels(rng, freq, *([talk] if n % 3 == 0 else []))
                                     for n in range(live.SECONDS)])
    now = levels(rng, freq, talk)
    assert live.peaks(ref, live.above(ref, freq, now), BANDS[RADIO]) == []


# Covers: RBP-006-20
def test_other_bins_are_never_compared():
    freq = np.arange(118e6, 137e6, STEP)
    ref = live.make_reference(freq, [np.zeros(freq.size)] * 2)
    assert live.above(ref, freq + 100, np.zeros(freq.size)) is None


def test_the_columns_keep_every_line_and_every_hole():
    values = np.zeros(2000)
    values[1234] = 30
    shown = live.columns(values)
    assert len(shown) == live.COLUMNS and max(shown) == 30
    values[:20] = np.nan
    assert live.columns(values)[0] is None and None not in live.columns(values)[10:]


def test_every_band_can_be_received_and_narrow_ones_with_their_neighbourhood():
    for band in BANDS:
        low, high = live.view_range(band)
        assert low <= band.low_mhz and high >= band.high_mhz and 3 <= round(high - low, 3) <= 20


# -- rtl_power that streams --------------------------------------------------- #

# Covers: RBP-006-10
def test_the_stream_asks_for_a_set_every_second(lib, power, cfg):
    with Stream(cfg, prepare(cfg), 118, 137) as stream:
        freq, level = live.bins(stream.read(10).hops)
    assert freq[0] == 118e6 and 136.9e6 < freq[-1] < 137e6 and np.max(level) < 0
    args = power.calls()[-1]
    assert args[args.index("-i") + 1] == "1" and "-1" not in args
    assert args[args.index("-g") + 1] == "32.8"
    assert not alive(power.pid())


# Covers: RBP-006-30
@pytest.mark.parametrize("mode, reason", [("dropped", "lost on USB"), ("unlocked", "not lock")])
def test_a_second_with_a_fault_has_no_levels(lib, power, cfg, mode, reason):
    with Stream(cfg, prepare(cfg), 118, 137) as stream:
        assert stream.read(10).hops
        power.set(mode)
        bad = until(lambda: next((s for s in [stream.read(10)] if s.fault), None))
        assert reason in bad.fault and bad.hops == []
        power.set("ok")
        until(lambda: not stream.read(10).fault)


# Covers: RBP-006-30
def test_silence_gives_nothing_and_an_end_is_an_error(lib, power, cfg):
    with Stream(cfg, prepare(cfg), 118, 137) as stream:
        assert stream.read(10)
        power.set("silent")
        until(lambda: stream.read(0.3) is None)
        power.set("gone")
        with pytest.raises(SdrError, match="usb gone"):
            while True:
                stream.read(5)


# -- the session, live --------------------------------------------------------- #

# Covers: RBP-006-10
def test_a_device_that_is_switched_on_appears(made, power):
    with_reference(made)
    assert until(lambda: last(made).get("peaks") == [])
    power.noise((119.98, 120.01, 20), (118, 137, 5))
    peak = until(lambda: (last(made).get("peaks") or [None])[0])
    assert peak["peak_mhz"] == pytest.approx(120, abs=0.03) and peak["increase_db"] > 20
    made.watch(peak["peak_mhz"])
    assert until(lambda: last(made).get("watch")) > 20
    made.spot("data cable")
    made.mark("display on")
    state = made.state()
    assert state["spots"][0]["db"] > 20 and state["marks"][0]["text"] == "display on"


# Covers: RBP-006-20
def test_without_a_reference_there_is_no_increase(made, power):
    power.noise((118, 137, 20))
    made.open(RADIO)
    until(lambda: "now" in last(made))
    assert not {"added", "peaks", "watch"} & set(last(made))
    assert made.state()["reference"] is None


# Covers: RBP-006-20
def test_a_reference_is_only_for_its_band_and_gain(made):
    with_reference(made)
    assert made.state()["reference"]["smallest_db"] >= live.MIN_DB
    made.open(GPS)
    until(lambda: "now" in last(made))
    assert made.state()["reference"] is None and "added" not in last(made)
    made.open(RADIO)                                    # still the same receiver and gain
    until(lambda: "added" in last(made))
    made.set_gain(20)
    until(lambda: "now" in last(made))
    assert made.state()["reference"] is None and "added" not in last(made)
    assert made.state()["receiver"]["gain_db"] == 20.7


# Covers: RBP-006-30
def test_a_lost_second_is_sent_without_values(made, power):
    with_reference(made)
    power.set("dropped")
    lost = until(lambda: last(made) if last(made).get("lost") else None)
    assert "USB" in lost["lost"] and not {"now", "added", "peaks"} & set(lost)


# Covers: RBP-006-30
def test_an_overloaded_receiver_shows_no_increase(made, lib, power):
    with_reference(made)
    lib.sample = 255
    made.open(RADIO)
    until(lambda: "now" in last(made))
    assert made.state()["live"]["overloaded_mhz"] and "added" not in last(made)
    made.take_reference()                               # and no reference can be made of it
    until(lambda: "now" in last(made))
    assert made.state()["reference"] is None and made.state()["live"]["taking"] is None


# Covers: RBP-006-30
# Covers: RBP-006-70
def test_an_unplugged_receiver_ends_live_and_empties_the_history(made, power):
    with_reference(made)
    pid = power.pid()
    power.set("gone")
    until(lambda: made.state()["mode"] == "idle")
    assert "usb gone" in made.state()["message"] and last(made) == {} and not alive(pid)


def test_a_band_the_tuner_does_not_reach(made, lib):
    lib.tuner = 2                                       # FC0012, up to 948 MHz
    made.open(GPS)
    assert "does not reach GPS L1" in until(lambda: made.state()["message"])


# Covers: RBP-006-70
def test_live_ends_without_a_page(made, power, lib, monkeypatch):
    monkeypatch.setattr(session, "NO_PAGE_S", 0.2)
    made.open(RADIO)
    until(lambda: "now" in last(made))
    time.sleep(0.4)
    assert made.state()["mode"] == "live"               # the page is open
    made.leave(made.page)
    until(lambda: made.state()["mode"] == "idle")
    assert "no page was open" in made.state()["message"]
    assert not alive(power.pid()) and lib.opened == lib.closed


# Covers: RBP-006-70
def test_the_end_of_the_program_frees_the_receiver(made, power, lib):
    made.open(RADIO)
    until(lambda: "now" in last(made))
    made.close()
    assert not alive(power.pid()) and lib.opened == lib.closed
    made.open(RADIO)                                    # a late command starts nothing
    assert not alive(power.pid())


def test_a_page_that_does_not_read_is_dropped(made):
    for n in range(300):
        made._second(now=[n])
    events = [made.page.get_nowait() for _ in range(made.page.qsize())]
    assert events == [("end", None)]


# -- the session, scans -------------------------------------------------------- #

def scan_all(s, power, noise=None):
    for step in s.state()["steps"]:
        power.noise(*(noise or {}).get(step["label"], ()))
        s.scan(step["label"])
        until(lambda: s.state()["mode"] == "idle", 30)
        assert s.state()["message"] == ""


# Covers: RBP-006-40
def test_the_procedure_gives_the_files_and_the_report_of_the_command_line(made, power, tmp_path):
    made.set_antenna("whip on the glareshield")
    made.add_device("USB charger")
    scan_all(made, power, {"usb-charger": [(118, 137, 6)]})
    folder = made.folder
    names = {p.name for p in folder.iterdir()}
    assert names == {f"{n}.scan.json" for n in ("off-1", "off-2", "usb-charger", "off-3")}
    found = made.result()
    assert found.worst[0].device == "USB charger" and found.worst[0].band == "Radio"

    other = tmp_path / "by-command"
    other.mkdir()
    for name in names:
        shutil.copy(folder / name, other)
    assert cli.main(["compare", "--dir", str(other)]) == 0
    for name in ("report.html", "report.csv", "report.json"):
        assert (other / name).read_bytes() == (folder / name).read_bytes()

    config = tmp_path / "c.json"
    config.write_text(json.dumps({"scan": {"rtl_power": str(power.path), "integration_s": 1}}))
    assert cli.main(["scan", "--label", "off-4", "--dir", str(other), "--config", str(config),
                     "--antenna", "whip on the glareshield"]) == 0
    a, b = (json.loads(p.read_text()) for p in (folder / "off-1.scan.json",
                                                other / "off-4.scan.json"))
    assert a.keys() == b.keys() and a["settings"] == b["settings"] and a["gain_db"] == b["gain_db"]


# Covers: RBP-006-40
def test_a_session_goes_on_with_the_scans_in_its_folder(lib, power, cfg, make_scan, tmp_path):
    for scan in (make_scan("load-1"), make_scan("off-1"),
                 make_scan("usb-charger", device="USB charger"),
                 make_scan("usb-charger-2", device="USB charger")):
        store(scan, tmp_path)
    cfg["scan"]["antenna"] = ""
    s = Session(cfg, tmp_path)
    state = s.state()
    assert (state["devices"], state["antenna"], state["load"]) == (["USB charger"], "whip", True)
    assert [x["label"] for x in state["steps"] if x["done"]] == ["load-1", "off-1", "usb-charger"]
    with pytest.raises(Busy, match="another antenna"):
        s.set_antenna("loop")


# Covers: RBP-006-70
def test_a_scan_ends_what_was_live_and_goes_on_without_a_page(made, power, monkeypatch):
    monkeypatch.setattr(session, "NO_PAGE_S", 0.0)
    made.set_antenna("whip")
    made.open(RADIO)
    until(lambda: "now" in last(made))
    before = power.pid()
    made.scan("off-1")
    assert not alive(before)
    made.leave(made.page)
    until(lambda: made.state()["mode"] == "idle", 30)
    assert (made.folder / "off-1.scan.json").exists()


def test_a_scan_is_not_interrupted_but_by_the_builder(made, power, monkeypatch):
    monkeypatch.setenv("FAKE_SCAN", "30")
    made.set_antenna("whip")
    made.scan("off-1")
    until(lambda: made.state()["scan"]["part"] == 1)
    for command in (lambda: made.open(RADIO), lambda: made.set_gain(0), made.take_reference,
                    lambda: made.scan("off-2"), lambda: made.add_device("x")):
        with pytest.raises(Busy, match="scan is running"):
            command()
    pid = until(lambda: power.calls() and power.pid())
    made.stop()
    assert made.state()["message"] == "the scan was stopped" and not alive(pid)
    assert not made.folder.exists() or not list(made.folder.iterdir())


def test_a_scan_can_be_stopped(lib, power, cfg, tmp_path):
    power.set("hang")
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    with pytest.raises(ScanStopped):
        run_scan(cfg, "off-1", tmp_path, say=lambda _t: None, stop=stop)
    assert not list(tmp_path.glob("*.scan.json"))


def test_a_scan_is_replaced_only_when_asked(made, power):
    made.set_antenna("whip")
    made.scan("off-1")
    until(lambda: made.state()["mode"] == "idle", 30)
    with pytest.raises(Busy, match="scanned already"):
        made.scan("off-1")
    with pytest.raises(ValueError, match="no such step"):
        made.scan("../off-1")


def test_names_cannot_leave_the_folder_or_confuse_the_list(made):
    made.add_device("../../etc/x")
    made.add_device("off-1")
    assert [s["label"] for s in made.state()["steps"]] == [
        "off-1", "off-2", "etc-x", "device-off-1", "all-together", "off-3"]
    for bad in ("", "  ", "a\x00b", "x" * 81, 5, None, "OFF-1", "All together"):
        with pytest.raises(ValueError):
            made.add_device(bad)
    made.remove_device("off-1")
    assert made.state()["devices"] == ["../../etc/x"]


def test_removing_a_device_does_not_rename_another(made):
    made.add_device("lamp 1")
    made.add_device("lamp-1")
    with pytest.raises(Busy, match="same name"):
        made.remove_device("lamp 1")


@pytest.mark.parametrize("bad", [-1, 8, True, "1", None, 1.0])
def test_bad_values_are_refused(made, bad):
    with pytest.raises(ValueError):
        made.open(bad)
    with pytest.raises(ValueError):
        made.set_gain("1" if bad == "1" else 99)


# -- the table of the report ---------------------------------------------------- #

# Covers: RBP-006-40
def test_the_table_tells_not_scanned_from_nothing_found(make_scan):
    ranges = ((24, 900), (1085, 1095), (1560, 1590))
    result = compare([make_scan("off-1"), make_scan("off-2"),
                      make_scan("display", lines=[(121.5, 18)]),
                      make_scan("tablet", ranges=ranges), make_scan("off-3")])
    table = {row["band"]: dict(zip(result.devices, row["cells"], strict=True))
             for row in report.as_table(result)}
    assert list(table) == [b.name for b in BANDS]
    hit = table["Radio"]["display"]["finding"]
    assert hit["emergency"] and hit["increase_db"] == pytest.approx(18, abs=1.5)
    assert table["978 MHz"]["tablet"]["scanned"] == "no"
    assert table["978 MHz"]["display"]["scanned"] == "yes"
    assert table["Radio"]["tablet"]["finding"] is None
    assert table["Radio"]["tablet"]["under_db"] > 0


def test_scan_files_of_a_session_are_the_labels_of_the_guide(tmp_path):
    from rbemc.procedure import steps
    for step in steps(["USB charger", "Load bank"], load=True):
        assert scanfile.classify(step.label, step.device)[0] in ("off", "load", "device")
