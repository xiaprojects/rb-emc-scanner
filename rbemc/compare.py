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

"""What each device added: the scans with it on, over the scans with everything off.

Pure numpy, no receiver and no files.

- **Baseline**: for each bin, the highest of the "off" scans. A station that comes and goes and
  was seen in one of them is part of the surroundings.
- **Threshold**: from the differences between the "off" scans, never a fixed number of dB. Per
  block of neighbouring bins: how far the block moved, plus `sigmas` times its robust spread.
  Where one bin or its neighbours changed more than that by themselves, that change is added.
- **Repeats** of the same device: a bin counts only with the lowest of its increases.
- **Wide noise** often stays below the threshold of a single bin. The median of about 1 MHz of
  neighbours has far less noise and ignores single lines, so half the threshold is enough.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import combinations

import numpy as np

from rbemc.bands import BANDS, EMERGENCY_MHZ, TARGET_MHZ
from rbemc.scanfile import Scan

__all__ = ["BandView", "CompareError", "Comparison", "Finding", "Gap", "compare",
           "receiver_spurs"]

_BLOCK = 256            # bins that share a threshold
_MEDIAN = 101           # bins of the running median, about 1 MHz
_AROUND = 8             # neighbours whose own changes count
_JOIN = 5               # a hole of up to this many bins does not split a finding
_LINE = 12              # bins: a strong pure line is this wide with a Blackman-Harris window
_MAD = 1.4826           # median absolute deviation to standard deviation


class CompareError(ValueError):
    """These scans cannot be compared fairly."""


@dataclass
class Finding:
    device: str
    band: str                       # "" outside the aircraft bands
    rank: int                       # position in BANDS, len(BANDS) outside
    peak_mhz: float
    low_mhz: float
    high_mhz: float
    increase_db: float              # at the peak
    typical_db: float               # median over the width
    shape: str                      # "line", "wide" or "wide with a line"
    comb_khz: float | None = None   # spacing, when it is one of a regular series
    receiver_spur: bool = False     # the receiver makes a line here without an antenna
    emergency: bool = False         # covers 121.5 MHz

    @property
    def order(self) -> tuple:
        return (self.receiver_spur, self.rank, not self.emergency, -self.increase_db)


@dataclass
class Gap:
    low_mhz: float
    high_mhz: float
    devices: list[str]              # empty: missing for all


@dataclass
class BandView:
    name: str
    who: str
    scanned: str                    # "yes", "partly" or "no"
    smallest_db: float | None       # the smallest increase of a single line it could show


@dataclass
class Comparison:
    devices: list[str]
    findings: list[Finding]         # most serious first
    worst: list[Finding]            # at most five, one per device and band
    gaps: list[Gap]
    bands: list[BandView]
    warnings: list[str] = field(default_factory=list)
    setup: dict = field(default_factory=dict)


# -- fairness --------------------------------------------------------------- #

def _conditions(scan: Scan, with_antenna: bool = True) -> dict:
    m = scan.meta
    try:
        out = {"receiver": {k: m["receiver"][k] for k in ("name", "serial", "tuner")},
               "gain": m["gain_db"],
               **{k: m["settings"][k] for k in ("ppm", "bin_khz", "window", "crop_percent",
                                               "integration_s", "chunk_mhz", "ranges_mhz")}}
    except KeyError as e:
        raise CompareError(f"{scan.label}: the scan does not say its {e.args[0]}") from e
    if with_antenna:
        if not m["antenna"].strip():
            raise CompareError(f"{scan.label}: the scan does not say its antenna")
        out["antenna"] = m["antenna"].strip()
    return out


def _same_conditions(scans: Sequence[Scan], loads: Sequence[Scan]) -> None:
    first = scans[0]
    for scan in [*scans[1:], *loads]:
        antenna = scan.kind != "load"
        a, b = _conditions(first, antenna), _conditions(scan, antenna)
        for key, value in a.items():
            if b[key] != value:
                raise CompareError(f"{first.label} and {scan.label} were made with different "
                                   f"{key}: {value} and {b[key]}. Scan again with the same.")


# -- numbers ---------------------------------------------------------------- #

def _runs(freq: np.ndarray, step: np.ndarray) -> list[slice]:
    """Stretches without a hole in the frequencies."""
    cuts = np.flatnonzero(np.diff(freq) > 2.5 * np.maximum(step[:-1], step[1:])) + 1
    edges = [0, *cuts.tolist(), freq.size]
    return [slice(a, b) for a, b in zip(edges[:-1], edges[1:], strict=True) if b > a]


def _rolling(x: np.ndarray, width: int, fn) -> np.ndarray:
    """`fn` over a centred window, the ends reflected. Same length as `x`."""
    half = min(width // 2, x.size - 1)
    if half < 1:
        return x.copy()
    padded = np.pad(x, half, mode="reflect")
    return fn(np.lib.stride_tricks.sliding_window_view(padded, 2 * half + 1), axis=1)


def _common(scans: Sequence[Scan]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(freq, step, levels[scan, bin]) of the bins present in every scan."""
    freq = scans[0].freq
    for s in scans[1:]:
        freq = np.intersect1d(freq, s.freq, assume_unique=True)
    levels = np.array([s.db[np.searchsorted(s.freq, freq)] for s in scans])
    return freq, scans[0].step[np.searchsorted(scans[0].freq, freq)], levels


def _threshold(off: np.ndarray, runs: list[slice], sigmas: float) -> tuple[np.ndarray, np.ndarray]:
    """Per bin, the increase in dB that is more than the method's own noise: (for one bin,
    for the running median)."""
    single = np.zeros(off.shape[1])
    wide = np.zeros(off.shape[1])
    for i, j in combinations(range(off.shape[0]), 2):
        d = off[i] - off[j]
        for run in runs:
            x = d[run]
            blocks = np.array_split(np.arange(x.size), max(1, x.size // _BLOCK))
            base, half = np.empty(x.size), np.empty(x.size)
            for b in blocks:
                middle = np.median(x[b])
                spread = _MAD * np.median(np.abs(x[b] - middle))
                base[b] = abs(middle) + sigmas * spread
                half[b] = abs(middle) + sigmas / 2 * spread
            own = _rolling(np.abs(x), 2 * _AROUND + 1, np.max)
            single[run] = np.maximum(single[run], base + np.where(own > base, own, 0.0))
            wide[run] = np.maximum(wide[run], half)
    return single, wide


def _groups(hit: np.ndarray, zone: np.ndarray, runs: list[slice]) -> list[tuple[int, int]]:
    """(first, last) bins of each group of hits, never across a hole or the edge of a band."""
    out = []
    for run in runs:
        at = np.flatnonzero(hit[run]) + run.start
        if at.size:
            cuts = np.flatnonzero((np.diff(at) > _JOIN + 1) | (np.diff(zone[at]) != 0)) + 1
            out += [(int(g[0]), int(g[-1])) for g in np.split(at, cuts)]
    return out


def _zones(freq: np.ndarray) -> np.ndarray:
    """For each bin its position in BANDS, or len(BANDS)."""
    zone = np.full(freq.size, len(BANDS))
    for n, band in enumerate(BANDS):
        zone[(freq >= band.low_mhz * 1e6) & (freq <= band.high_mhz * 1e6)] = n
    return zone


def _mark_combs(findings: list[Finding], step_khz: float) -> None:
    """Four or more lines at equal distances come from one clock or switching supply."""
    lines = sorted((f for f in findings if f.shape == "line"), key=lambda f: f.peak_mhz)
    start = 0
    while start + 3 < len(lines):
        spacing = (lines[start + 1].peak_mhz - lines[start].peak_mhz) * 1e3
        end = start + 1
        while (end + 1 < len(lines) and
               abs((lines[end + 1].peak_mhz - lines[end].peak_mhz) * 1e3 - spacing)
               <= 2.1 * step_khz):
            end += 1
        if end - start >= 3 and spacing > 4 * step_khz:
            mean = (lines[end].peak_mhz - lines[start].peak_mhz) * 1e3 / (end - start)
            for f in lines[start:end + 1]:
                f.comb_khz = round(mean, 1)
            start = end
        else:
            start += 1


@dataclass
class _Added:
    findings: list[Finding]
    freq: np.ndarray
    runs: list[slice]
    step: np.ndarray
    threshold: np.ndarray


def _added(name: str, offs: Sequence[Scan], ons: Sequence[Scan], sigmas: float) -> _Added:
    freq, step, levels = _common([*offs, *ons])
    if not freq.size:
        raise CompareError(f"{name}: no frequency was scanned both with it on and with "
                           "everything off")
    off, on = levels[:len(offs)], levels[len(offs):]
    runs, zone = _runs(freq, step), _zones(freq)
    increase = on.min(axis=0) - off.max(axis=0)
    single, wide = _threshold(off, runs, sigmas)
    median = np.concatenate([_rolling(increase[r], _MEDIAN, np.median) for r in runs])
    hit = (increase > single) | (median > wide)

    findings = []
    for a, b in _groups(hit, zone, runs):
        part = slice(a, b + 1)
        peak = a + int(np.argmax(increase[part]))
        typical = float(np.median(increase[part]))
        if increase[peak] <= 0:
            continue
        shape = "line"
        if b - a + 1 > _LINE:
            shape = "wide"
            if increase[peak] - typical > max(6.0, single[peak]):
                shape = "wide with a line"
        n = int(zone[peak])
        low, high = freq[a] / 1e6, freq[b] / 1e6
        margin = step[a] / 1e6
        findings.append(Finding(
            name, BANDS[n].name if n < len(BANDS) else "", n, round(freq[peak] / 1e6, 3),
            round(low, 3), round(high, 3), round(float(increase[peak]), 1), round(typical, 1),
            shape, emergency=bool(low - margin <= EMERGENCY_MHZ <= high + margin)))
    _mark_combs(findings, float(np.median(step)) / 1e3)
    return _Added(findings, freq, runs, step, single)


# -- coverage --------------------------------------------------------------- #

def _missing(low: float, high: float, added: _Added) -> list[tuple[float, float]]:
    """The parts of low..high, in MHz, without measurements."""
    out, at = [], low
    for run in added.runs:
        half = float(added.step[run.start]) / 2e6
        a, b = added.freq[run.start] / 1e6 - half, added.freq[run.stop - 1] / 1e6 + half
        if b <= at or a >= high:
            continue
        if a - at > 4 * half:
            out.append((round(at, 3), round(a, 3)))
        at = max(at, b)
    # The last bins of a sweep end a little before the limit that was asked for.
    if high - at > 0.03:
        out.append((round(at, 3), high))
    return out


def _gaps(views: dict[str, _Added]) -> list[Gap]:
    where: dict[tuple[float, float], list[str]] = {}
    for name, added in views.items():
        for lo, hi in TARGET_MHZ:
            for gap in _missing(lo, hi, added):
                where.setdefault(gap, []).append(name)
    return [Gap(lo, hi, [] if len(names) == len(views) else names)
            for (lo, hi), names in sorted(where.items())]


def _band_views(views: dict[str, _Added]) -> list[BandView]:
    out = []
    for n, band in enumerate(BANDS):
        seen, whole = [], True
        for added in views.values():
            inside = _zones(added.freq) == n
            if inside.any():
                seen.append(float(np.median(added.threshold[inside])))
            whole = whole and not _missing(band.low_mhz, band.high_mhz, added)
        scanned = "no" if not seen else "yes" if whole else "partly"
        out.append(BandView(band.name, band.who, scanned, round(max(seen), 1) if seen else None))
    return out


# -- the whole -------------------------------------------------------------- #

def receiver_spurs(load: Scan, sigmas: float = 6.0) -> list[tuple[float, float]]:
    """Lines the receiver makes by itself, from a scan with a 50 ohm load: (MHz, dB above the
    noise beside it)."""
    out = []
    runs = _runs(load.freq, load.step)
    for run in runs:
        above = load.db[run] - _rolling(load.db[run], _MEDIAN, np.median)
        spread = _MAD * np.median(np.abs(above))
        hit = above > max(sigmas * spread, 0.01)
        for a, b in _groups(hit, np.zeros(hit.size), [slice(0, hit.size)]):
            peak = a + int(np.argmax(above[a:b + 1]))
            out.append((round(load.freq[run][peak] / 1e6, 3), round(float(above[peak]), 1)))
    return out


def _warnings(offs: Sequence[Scan], ons: Sequence[Scan], loads: Sequence[Scan],
              sigmas: float) -> list[str]:
    out = []
    for s in [*offs, *ons, *loads]:
        clipping = s.meta.get("clipping")
        if not clipping:
            out.append(f"{s.label}: it was not checked whether the receiver was overloaded.")
        elif clipping.get("overloaded"):
            out.append(f"{s.label}: the receiver was overloaded near {clipping['at_mhz']:.1f} MHz "
                       "and makes false signals. Repeat all the scans with a lower gain.")
        for f in s.meta.get("failed", []):
            out.append(f"{s.label}: {f['low_mhz']:.1f} to {f['high_mhz']:.1f} MHz failed "
                       f"({f['reason']}).")
    if not loads:
        out.append("There is no scan with a 50 ohm load, so lines that the receiver makes by "
                   "itself could not be recognised.")
    if offs[-1].meta["started"] < max(s.meta["started"] for s in ons):
        out.append("There is no \"off\" scan after the last device: a change in the surroundings "
                   "can look like a device. Scan off once more at the end.")
    elif len(offs) > 2:
        moved = _added("", offs[:-1], offs[-1:], sigmas).findings
        if moved:
            worst = max(moved, key=lambda f: f.increase_db)
            out.append(f"The surroundings changed during the scans: the last \"off\" scan is "
                       f"higher in {len(moved)} place(s), most at {worst.peak_mhz:.3f} MHz "
                       f"(+{worst.increase_db:g} dB). Repeat to confirm the findings.")
    if offs[0].meta["receiver"]["serial"] in ("", "00000001"):
        out.append("The receiver has no serial number of its own, so it could not be checked that "
                   "all the scans used the same one.")
    return out


def compare(scans: Sequence[Scan], sigmas: float = 6.0) -> Comparison:
    """Compare scans of any order and kind. Raises `CompareError` if that would be unfair."""
    ordered = sorted(scans, key=lambda s: s.meta["started"])
    offs = [s for s in ordered if s.kind == "off"]
    ons = [s for s in ordered if s.kind == "device"]
    loads = [s for s in ordered if s.kind == "load"]
    if len(offs) < 2:
        raise CompareError("two scans with everything off are needed (off-1, off-2): their "
                           "difference is the noise of the method")
    if not ons:
        raise CompareError("there is no scan with a device on")
    _same_conditions([*offs, *ons], loads)
    for a, b in combinations([*offs, *ons], 2):
        if a.meta["started"] == b.meta["started"] or np.array_equal(a.db, b.db):
            raise CompareError(f"{a.label} and {b.label} are the same scan twice")
    if not _common(offs)[0].size:
        raise CompareError("the \"off\" scans have no frequency in common")

    devices = list(dict.fromkeys(s.meta["device"] for s in ons))
    views = {name: _added(name, offs, [s for s in ons if s.meta["device"] == name], sigmas)
             for name in devices}
    findings = [f for v in views.values() for f in v.findings]
    if loads:
        spurs = np.array([mhz for load in loads for mhz, _ in receiver_spurs(load, sigmas)])
        near = 2.5 * float(np.median(offs[0].step)) / 1e6
        for f in findings:
            f.receiver_spur = f.shape == "line" and bool(
                spurs.size and np.min(np.abs(spurs - f.peak_mhz)) <= near)
    findings.sort(key=lambda f: f.order)

    first: dict[tuple[str, str], Finding] = {}
    for f in findings:
        if f.band and not f.receiver_spur:
            first.setdefault((f.device, f.band), f)
    receiver = offs[0].meta["receiver"]
    setup = {"receiver": receiver.get("product") or receiver["name"], "tuner": receiver["tuner"],
             "gain_db": offs[0].meta["gain_db"], "antenna": offs[0].meta["antenna"],
             "first_scan": ordered[0].meta["started"], "last_scan": ordered[-1].meta["started"],
             "scans": [s.label for s in ordered]}
    return Comparison(devices, findings, list(first.values())[:5], _gaps(views),
                      _band_views(views), _warnings(offs, ons, loads, sigmas), setup)
