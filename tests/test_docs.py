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

"""The documents for builders stay true to the program."""

import re
import shlex
from pathlib import Path

import pytest

from rbemc.__main__ import _parser
from rbemc.bands import BANDS

DOCS = Path(__file__).resolve().parents[1] / "docs"
GUIDE = (DOCS / "builder-guide.md").read_text()
FREQUENCIES = (DOCS / "frequencies.md").read_text()


def rows(heading):
    section = FREQUENCIES.split(f"\n## {heading}\n")[1].split("\n## ")[0]
    table = [[c.strip() for c in x.strip("|").split("|")]
             for x in section.splitlines() if x.startswith("|")]
    return table[2:]


@pytest.mark.parametrize("row", rows("Clocks"), ids=lambda r: r[0])
def test_the_multiples_of_each_clock_are_right_and_complete(row):
    clock = float(row[0])
    listed = {int(n): float(f) for f, n in re.findall(r"([\d.]+) \((\d+)×\)", row[2])}
    expected = {n: n * clock for n in range(1, 200)
                if any(b.low_mhz <= n * clock <= b.high_mhz for b in BANDS)}
    assert listed == pytest.approx(expected)
    assert bool(listed) != (row[2] == "none")


def test_the_count_of_clocks_at_120_mhz():
    count = sum(" 120 (" in " " + r[2] for r in rows("Clocks"))
    assert count == 4 and "collects four of these clocks" in FREQUENCIES


def test_the_radio_channels_whose_multiples_reach_gps():
    gps = BANDS[0]
    for channels, multiple, closest in rows("Your own radio and GPS"):
        n = int(multiple.removesuffix("th"))
        low, high = map(float, channels.split(" - "))
        assert low == pytest.approx(gps.low_mhz / n, abs=0.01)
        assert high == pytest.approx(gps.high_mhz / n, abs=0.01)
        assert float(closest) == pytest.approx(1575.42 / n, abs=0.001)


# Covers: RBP-004-30
def test_the_bands_are_those_of_the_report_in_the_same_order():
    listed = [tuple(map(float, re.match(r"([\d.]+) - ([\d.]+)", r[0]).groups()))
              for r in rows("Bands your receivers use")]
    assert listed == [(b.low_mhz, b.high_mhz) for b in BANDS]


def test_the_commands_in_the_guide_exist():
    commands = re.findall(r"^rbemc (.+)$", GUIDE, re.M)
    assert len(commands) >= 4
    for command in commands:
        _parser().parse_args(shlex.split(command))


# Covers: RBP-004-60
def test_the_guide_never_lets_the_scanner_stay_connected_during_a_call():
    assert "Nobody transmits on the aircraft while the scanner's receiver is connected" in GUIDE
    assert "never on 121.5 MHz" in GUIDE
    assert "must be unplugged during any transmission" in " ".join(FREQUENCIES.split())


def test_links_between_the_documents_work():
    def anchors(text):
        return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-")
                for h in re.findall(r"^#+ (.+)$", text, re.M)}
    for name in ("builder-guide.md", "frequencies.md"):
        for target in re.findall(r"\]\(([^)]+)\)", (DOCS / name).read_text()):
            if target.startswith("http"):
                continue
            file, _, anchor = target.partition("#")
            path = (DOCS / file).resolve() if file else DOCS / name
            assert path.exists(), target
            assert not anchor or anchor in anchors(path.read_text()), target
