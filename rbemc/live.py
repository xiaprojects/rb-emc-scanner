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
"""The live view, pure numpy: a reference taken with everything off, and what is above it now.

This is for searching. It makes no finding and writes no report: one second against a reference is
much less than two "off" scans, a threshold from their difference and a last "off" scan. The
reference is never compared with a scan file, because the tuning steps differ.
"""

from __future__ import annotations

import warnings
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from rbemc.bands import EMERGENCY_MHZ, Band
from rbemc.compare import _LINE, _MAD, _MEDIAN, _groups, _rolling, _runs

__all__ = ["COLUMNS", "MIN_DB", "SECONDS", "Peak", "Reference", "above", "bins", "columns",
           "make_reference", "peaks", "view_range"]

#: Seconds averaged for a reference.
SECONDS = 10
#: Never report less than this: the level of a receiver drifts, and live has no second reference.
MIN_DB = 2.0
#: Values sent to the page for one line of the graph.
COLUMNS = 480
_NARROWEST_MHZ = 3.0
_SIGMAS = 6.0


@dataclass(frozen=True)
class Reference:
    freq: np.ndarray                # Hz
    level: np.ndarray               # dB, the average
    threshold: np.ndarray           # dB, the smallest increase of a single bin that counts


@dataclass(frozen=True)
class Peak:
    low_mhz: float
    high_mhz: float
    peak_mhz: float
    increase_db: float
    shape: str                      # "line" or "wide"
    emergency: bool


def view_range(band: Band) -> tuple[float, float]:
    """What is received for a band: a very narrow one with its neighbourhood."""
    extra = max(0.0, _NARROWEST_MHZ - (band.high_mhz - band.low_mhz)) / 2
    return round(band.low_mhz - extra, 3), round(band.high_mhz + extra, 3)


def bins(hops: Sequence[tuple[float, float, list[float]]]) -> tuple[np.ndarray, np.ndarray]:
    """(Hz, dB) of one second of rtl_power. A level that is not a number is NaN."""
    freq = np.concatenate([np.rint(low + np.arange(len(db)) * step) for low, step, db in hops])
    level = np.concatenate([np.asarray(db, dtype=float) for _, _, db in hops])
    freq, first = np.unique(freq.astype(np.int64), return_index=True)
    level = level[first]
    level[~np.isfinite(level)] = np.nan
    return freq, level


def make_reference(freq: np.ndarray, seconds: Sequence[np.ndarray]) -> Reference:
    rows = np.array(seconds)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)         # a bin without any level
        level = 10 * np.log10(np.nanmean(10 ** (rows / 10), axis=0))
        away = np.nan_to_num(np.nanmax(np.abs(rows - level), axis=0))
    typical = np.empty(freq.size)
    difference = np.nan_to_num(rows - level)
    for block in np.array_split(np.arange(freq.size), max(1, freq.size // 256)):
        typical[block] = _MAD * np.median(np.abs(difference[:, block]))
    # A station that comes and goes while everything is off must not look like a device later.
    own = _rolling(away, 5, np.max)
    return Reference(freq, level, np.maximum(MIN_DB, _SIGMAS * typical + own))


def above(ref: Reference, freq: np.ndarray, level: np.ndarray) -> np.ndarray | None:
    """dB above the reference, or None when the two are not of the same bins."""
    return level - ref.level if np.array_equal(freq, ref.freq) else None


def peaks(ref: Reference, increase: np.ndarray, band: Band, most: int = 6) -> list[Peak]:
    """What stands above the reference inside the band, strongest first."""
    x = np.nan_to_num(increase, nan=0.0)
    mhz = ref.freq / 1e6
    inside = (mhz >= band.low_mhz) & (mhz <= band.high_mhz)
    runs = _runs(ref.freq, np.full(ref.freq.size, float(np.median(np.diff(ref.freq)))))
    median = np.concatenate([_rolling(x[r], _MEDIAN, np.median) for r in runs])
    wide = (median > MIN_DB) & inside
    line = (x - np.maximum(median, 0) > ref.threshold) & inside
    zone = inside.astype(int)
    out = []
    for hit, is_wide in ((line, False), (wide, True)):
        for a, b in _groups(hit, zone, runs):
            part = x[a:b + 1]
            top = a + int(np.argmax(part))
            value = float(np.median(part)) if is_wide else float(x[top])
            shape = "wide" if is_wide or b - a + 1 > _LINE else "line"
            out.append(Peak(round(mhz[a], 3), round(mhz[b], 3), round(mhz[top], 3),
                            round(value, 1), shape,
                            bool(mhz[a] - 0.02 <= EMERGENCY_MHZ <= mhz[b] + 0.02)))
    return sorted(out, key=lambda p: -p.increase_db)[:most]


def columns(values: np.ndarray) -> list[float | None]:
    """At most COLUMNS values, each the highest of its bins, so that no line is lost."""
    n = min(COLUMNS, values.size)
    edges = np.linspace(0, values.size, n + 1).astype(int)[:-1]
    out = np.fmax.reduceat(values, edges)
    return [round(float(v), 1) if np.isfinite(v) else None for v in out]
