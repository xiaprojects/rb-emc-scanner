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

"""The aircraft bands, in order of risk, and the ranges a complete scan covers."""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["BANDS", "Band", "EMERGENCY_MHZ", "TARGET_MHZ"]


@dataclass(frozen=True)
class Band:
    name: str
    low_mhz: float
    high_mhz: float
    who: str


#: Most serious first. They must not overlap.
BANDS = (
    Band("GPS L1", 1565.42, 1585.42, "GPS position"),
    Band("Radio", 118.0, 137.0, "voice radio, with 121.5 MHz emergency"),
    Band("1090 MHz", 1088.0, 1092.0, "traffic, 1090ES"),
    Band("868 MHz", 868.0, 868.6, "FLARM and OGN in Europe"),
    Band("VOR and localizer", 108.0, 118.0, "VOR and ILS localizer"),
    Band("978 MHz", 977.0, 979.0, "UAT traffic, United States"),
    Band("Glide slope", 329.0, 335.0, "ILS glide slope"),
    Band("406 MHz", 406.0, 406.1, "emergency beacon"),
)

EMERGENCY_MHZ = 121.5

#: What the report answers for: anything of this that was not scanned is listed.
TARGET_MHZ = ((0.0, 1000.0), (1088.0, 1092.0), (1565.42, 1585.42))
