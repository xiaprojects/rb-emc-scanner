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

import numpy as np
import pytest

from rbemc.bands import BANDS
from rbemc.compare import CompareError, compare, receiver_spurs


def near(findings, mhz):
    return [f for f in findings if abs(f.peak_mhz - mhz) < 0.03]


# Covers: RBP-004-20
def test_nothing_changed_gives_an_empty_report(make_scan):
    c = compare([make_scan("off-1"), make_scan("off-2"), make_scan("display"), make_scan("off-3")])
    assert c.findings == [] and c.worst == []


# Covers: RBP-004-20
def test_false_findings_stay_rare_over_many_comparisons(make_scan):
    found = [f for _ in range(12) for f in compare(
        [make_scan("off-1"), make_scan("off-2"), make_scan("x")]).findings]
    assert found == []


# Covers: RBP-004-20
def test_one_line_is_found_with_its_device_frequency_and_level(make_scan):
    c = compare([make_scan("off-1"), make_scan("off-2"), make_scan("radio"),
                 make_scan("display", lines=[(121.5, 18)]), make_scan("off-3")])
    (f,) = c.findings
    assert (f.device, f.band, f.shape, f.emergency) == ("display", "Radio", "line", True)
    assert f.peak_mhz == pytest.approx(121.5, abs=0.02)
    assert f.increase_db == pytest.approx(18, abs=1.5)


# Covers: RBP-004-20
def test_a_comb_is_recognised_as_one_series(make_scan):
    teeth = [(120 + 1.25 * n, 15) for n in range(10)]
    c = compare([make_scan("off-1"), make_scan("off-2"), make_scan("usb", lines=teeth)])
    assert len(c.findings) == 10
    assert all(f.comb_khz == pytest.approx(1250, abs=5) for f in c.findings)


# Covers: RBP-004-20
@pytest.mark.parametrize("level", [1.2, 6.0])
def test_wide_noise_is_one_finding_even_when_weak(make_scan, level):
    c = compare([make_scan("off-1"), make_scan("off-2"),
                 make_scan("psu", wide=[(140, 160, level)])])
    (f,) = c.findings
    assert f.shape == "wide" and f.band == ""
    assert f.low_mhz == pytest.approx(140, abs=0.7) and f.high_mhz == pytest.approx(160, abs=0.7)
    assert f.typical_db == pytest.approx(level, abs=0.3)


# Covers: RBP-004-20
def test_a_line_inside_wide_noise_is_still_named(make_scan):
    c = compare([make_scan("off-1"), make_scan("off-2"),
                 make_scan("psu", wide=[(140, 160, 4)], lines=[(150, 25)])])
    (f,) = c.findings
    assert f.shape == "wide with a line" and f.peak_mhz == pytest.approx(150, abs=0.02)


# Covers: RBP-004-20
def test_a_station_that_comes_and_goes_between_the_off_scans_is_not_a_device(make_scan):
    c = compare([make_scan("off-1"), make_scan("off-2", lines=[(124.4, 25)]),
                 make_scan("display", lines=[(124.4, 27)])])
    assert c.findings == []


# Covers: RBP-004-20
def test_a_station_in_one_repeat_only_is_not_a_device(make_scan):
    c = compare([make_scan("off-1"), make_scan("off-2"),
                 make_scan("display-1", lines=[(124.4, 25), (130, 20)]),
                 make_scan("display-2", lines=[(130, 20)])])
    assert c.devices == ["display"]
    assert [round(f.peak_mhz) for f in c.findings] == [130]


# Covers: RBP-004-20
def test_the_threshold_follows_the_noise_of_the_method(make_scan):
    def smallest(noise, drift):
        c = compare([make_scan("off-1", noise=noise), make_scan("off-2", noise=noise, drift=drift),
                     make_scan("x", noise=noise)])
        return c.bands[1].smallest_db
    assert smallest(0.2, 0) < smallest(0.6, 0) < smallest(0.6, 3)


# Covers: RBP-004-20
def test_changed_surroundings_are_reported(make_scan):
    c = compare([make_scan("off-1"), make_scan("off-2"), make_scan("x"),
                 make_scan("off-3", lines=[(300, 20)])])
    (warning,) = [w for w in c.warnings if "surroundings changed" in w]
    assert "1 place(s)" in warning and ("299.99" in warning or "300.0" in warning)


def test_missing_last_off_scan_is_reported(make_scan):
    c = compare([make_scan("off-1"), make_scan("off-2"), make_scan("x")])
    assert any("Scan off once more" in w for w in c.warnings)


# Covers: RBP-004-30
def test_findings_are_ranked_by_band_then_level(make_scan):
    c = compare([make_scan("off-1"), make_scan("off-2"), make_scan(
        "x", lines=[(500, 40), (110, 30), (125, 12), (130, 25), (121.5, 9), (1575.42, 8)])])
    assert [round(f.peak_mhz, 1) for f in c.findings] == [1575.4, 121.5, 130, 125, 110, 500]
    # One line for each device and band, and nothing from outside the bands.
    assert [f.band for f in c.worst] == ["GPS L1", "Radio", "VOR and localizer"]


# Covers: RBP-004-30
@pytest.mark.parametrize("band", BANDS, ids=lambda b: b.name)
def test_every_band_is_recognised(make_scan, band):
    middle = (band.low_mhz + band.high_mhz) / 2
    c = compare([make_scan("off-1"), make_scan("off-2"), make_scan("x", lines=[(middle, 20)])])
    assert near([f for f in c.findings if f.band == band.name], middle)


# Covers: RBP-004-30
def test_wide_noise_across_bands_counts_in_each(make_scan):
    c = compare([make_scan("off-1"), make_scan("off-2"), make_scan("psu", wide=[(100, 150, 8)])])
    assert {f.band for f in c.findings} == {"Radio", "VOR and localizer", ""}


# Covers: RBP-004-10
def test_ranges_and_bands_that_were_not_scanned_are_stated(make_scan):
    short = ((24, 948),)
    c = compare([make_scan(n, ranges=short) for n in ("off-1", "off-2", "x")])
    gaps = [(round(g.low_mhz), round(g.high_mhz)) for g in c.gaps]
    assert gaps == [(0, 24), (948, 1000), (1088, 1092), (1565, 1585)]
    seen = {b.name: b.scanned for b in c.bands}
    assert seen["GPS L1"] == seen["1090 MHz"] == seen["978 MHz"] == "no"
    assert seen["Radio"] == "yes"
    assert next(b for b in c.bands if b.name == "GPS L1").smallest_db is None


# Covers: RBP-004-10
def test_a_hole_in_one_device_scan_is_stated_for_that_device_only(make_scan):
    c = compare([make_scan("off-1"), make_scan("off-2"), make_scan("a"),
                 make_scan("b", ranges=RANGES_WITHOUT_GPS)])
    assert [(g.devices) for g in c.gaps if g.low_mhz > 1500] == [["b"]]
    assert {b.name: b.scanned for b in c.bands}["GPS L1"] == "partly"


RANGES_WITHOUT_GPS = ((24, 1000), (1085, 1095))


# Covers: RBP-004-50
@pytest.mark.parametrize("change, word", [
    ({"gain_db": 20.7}, "gain"),
    ({"antenna": "loop"}, "antenna"),
    ({"receiver": {"name": "Generic", "serial": "B2", "tuner": "R820T"}}, "receiver"),
    ({"receiver": {"name": "Generic", "serial": "A1", "tuner": "FC0012"}}, "receiver"),
    ({"settings": {"ppm": 0}}, "does not say"),
    ({"antenna": " "}, "antenna"),
])
def test_unfair_comparisons_are_refused(make_scan, change, word):
    with pytest.raises(CompareError, match=word):
        compare([make_scan("off-1"), make_scan("off-2"), make_scan("x", **change)])


# Covers: RBP-004-50
def test_a_load_scan_needs_the_same_gain_but_not_the_antenna(make_scan):
    scans = [make_scan("off-1"), make_scan("off-2"), make_scan("x")]
    compare([*scans, make_scan("load-1")])
    with pytest.raises(CompareError, match="gain"):
        compare([*scans, make_scan("load-1", gain_db=20.7)])


def test_too_few_or_repeated_scans_are_refused(make_scan):
    off, x = make_scan("off-1"), make_scan("x")
    with pytest.raises(CompareError, match="two scans"):
        compare([off, x])
    with pytest.raises(CompareError, match="same scan twice"):
        compare([off, off, x])
    with pytest.raises(CompareError, match="no scan with a device"):
        compare([off, make_scan("off-2")])


def test_receiver_spurs_are_marked_and_go_last(make_scan):
    load = make_scan("load-1", stations=(), lines=[(125, 15)])
    assert [mhz for mhz, _ in receiver_spurs(load)] == [pytest.approx(125, abs=0.02)]
    c = compare([load, make_scan("off-1"), make_scan("off-2"),
                 make_scan("x", lines=[(125, 15), (500, 10)])])
    assert [f.receiver_spur for f in c.findings] == [False, True]
    assert c.worst == []


def test_overload_failed_chunks_and_unchecked_clipping_are_warned_about(make_scan):
    bad = {"fraction": 0.1, "at_mhz": 98.1, "overloaded": True}
    failed = [{"low_mhz": 1560, "high_mhz": 1590, "reason": "the tuner did not lock"}]
    second = make_scan("off-2")
    second.meta["clipping"] = None
    c = compare([make_scan("off-1", clipping=bad), second, make_scan("x", failed=failed)])
    text = "\n".join(c.warnings)
    assert "off-1: the receiver was overloaded near 98.1" in text
    assert "off-2: it was not checked" in text
    assert "did not lock" in text


def test_input_scans_are_not_changed(make_scan):
    scans = [make_scan("off-1"), make_scan("off-2"), make_scan("x")]
    before = [s.db.copy() for s in scans]
    compare(scans)
    assert all(np.array_equal(a, s.db) for a, s in zip(before, scans, strict=True))
