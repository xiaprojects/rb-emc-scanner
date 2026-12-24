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

import csv
import io
import json
import re

import pytest

from rbemc import report
from rbemc.compare import compare

FORBIDDEN = re.compile(r"db\s*[µuμ]v|\bpass(ed|es)?\b|complian|certif|approved|airworth|"
                       r"flight.ready|\bsafe\b", re.I)


@pytest.fixture
def noisy(make_scan):
    return compare([make_scan("off-1"), make_scan("off-2"), make_scan(
        "psu", device="Display <supply>", lines=[(121.5, 18)], wide=[(140, 160, 6)])])


@pytest.fixture
def empty(make_scan):
    return compare([make_scan("off-1"), make_scan("off-2"), make_scan("x"), make_scan("off-3")])


def renderings(c):
    return [report.as_text(c), report.as_html(c), report.as_csv(c), report.as_json(c)]


# Covers: RBP-004-40
def test_no_report_speaks_of_limits_met_or_absolute_levels(noisy, empty):
    for text in renderings(noisy) + renderings(empty):
        assert not FORBIDDEN.search(text), FORBIDDEN.search(text)


# Covers: RBP-004-40
def test_every_report_for_people_says_the_levels_are_relative(noisy, empty):
    for c in (noisy, empty):
        for text in (report.as_text(c), report.as_html(c)):
            assert all(limit in text for limit in report.LIMITS)


# Covers: RBP-004-10
def test_an_empty_report_states_what_it_cannot_show(empty):
    for text in (report.as_text(empty), report.as_html(empty)):
        assert report.NOTHING in text
        assert "0 to 24 MHz" in text


# Covers: RBP-004-20
def test_the_report_names_device_level_and_frequency(noisy):
    text = report.as_text(noisy)
    assert re.search(r"1\. Display <supply> adds 1[78]\.\d dB at 121\.\d+ MHz \(Radio\)", text)
    assert "switching supply" in text


def test_the_page_works_offline_and_escapes_names(noisy):
    page = report.as_html(noisy)
    assert "Display &lt;supply&gt;" in page and "<supply>" not in page
    assert not re.search(r"https?://|<script|<link|<img|@import|url\(", page)


def test_the_serial_number_stays_out_of_the_reports(noisy):
    assert not any("serial" in t.lower() and "A1" in t for t in renderings(noisy))


def test_files(noisy, tmp_path):
    names = [p.name for p in report.write(noisy, tmp_path / "new")]
    assert names == ["report.html", "report.csv", "report.json"]
    rows = list(csv.DictReader(io.StringIO((tmp_path / "new/report.csv").read_text())))
    data = json.loads((tmp_path / "new/report.json").read_text())
    assert len(rows) == len(data["findings"]) == len(noisy.findings)
    assert rows[0]["device"] == "Display <supply>"
