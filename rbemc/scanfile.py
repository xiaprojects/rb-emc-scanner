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

"""One scan on disk: `<label>.scan.json`, with everything a fair comparison needs to know.

The format only grows: readers ignore what they do not know, and refuse a file that lacks a
field they need. A level that could not be measured is absent, never a number.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

__all__ = ["Scan", "ScanFileError", "SUFFIX", "classify", "load", "path_for", "save"]

FORMAT = 1
SUFFIX = ".scan.json"
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_REQUIRED = {"format": int, "label": str, "kind": str, "device": str, "started": str,
             "receiver": dict, "gain_db": (int, float), "antenna": str, "settings": dict,
             "hops": list}


class ScanFileError(ValueError):
    """A scan file, or its label, that cannot be used."""


@dataclass(frozen=True)
class Scan:
    """`freq` in Hz, ascending and unique. `db` is relative to nothing in particular: only
    differences between two scans with the same settings mean something."""

    meta: dict
    freq: np.ndarray
    db: np.ndarray
    step: np.ndarray

    @property
    def label(self) -> str:
        return self.meta["label"]

    @property
    def kind(self) -> str:
        return self.meta["kind"]


def classify(label: str, device: str | None = None) -> tuple[str, str]:
    """(kind, device) of a label: off-1 is "off", load-1 is "load", display-2 is the second
    scan of the device "display"."""
    if not _LABEL.match(label):
        raise ScanFileError(f"label {label!r}: use letters, digits, '-', '_' and '.' only")
    word = label.lower()
    for kind in ("off", "load"):
        if word == kind or word.startswith(kind + "-"):
            if device:
                raise ScanFileError(f"label {label!r} is for a scan with no device on: "
                                    f"choose another label for {device!r}")
            return kind, ""
    return "device", device or re.sub(r"-\d+\Z", "", label)


def path_for(folder: Path, label: str) -> Path:
    return folder / f"{label}{SUFFIX}"


def _json_level(value: float) -> float | None:
    return round(value, 2) if math.isfinite(value) else None


def save(path: Path, meta: dict, hops: list[tuple[float, float, list[float]]]) -> None:
    """Write the scan. `hops` are (Hz of the first bin, Hz per bin, levels)."""
    data = {"format": FORMAT, **meta,
            "hops": [{"low_hz": low, "step_hz": step, "db": [_json_level(v) for v in levels]}
                     for low, step, levels in hops]}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def load(path: Path) -> Scan:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ScanFileError(f"cannot read {path}: {e.strerror}") from e
    except ValueError as e:
        raise ScanFileError(f"{path}: not a scan file: {e}") from e
    if not isinstance(data, dict):
        raise ScanFileError(f"{path}: not a scan file")
    for key, kind in _REQUIRED.items():
        if not isinstance(data.get(key), kind):
            raise ScanFileError(f"{path}: not a usable scan, {key!r} is missing or wrong")
    if data["format"] != FORMAT:
        raise ScanFileError(f"{path}: format {data['format']}, this version reads {FORMAT}")
    freqs, levels, steps = [], [], []
    try:
        for hop in data.pop("hops"):
            db = np.array([math.nan if v is None else v for v in hop["db"]], dtype=float)
            freqs.append(np.rint(hop["low_hz"] + np.arange(db.size) * hop["step_hz"]))
            levels.append(db)
            steps.append(np.full(db.size, float(hop["step_hz"])))
    except (KeyError, TypeError, ValueError) as e:
        raise ScanFileError(f"{path}: damaged levels: {e!r}") from e
    freq = np.concatenate(freqs).astype(np.int64) if freqs else np.empty(0, np.int64)
    db = np.concatenate(levels) if levels else np.empty(0)
    step = np.concatenate(steps) if steps else np.empty(0)
    ok = np.isfinite(db)
    freq, first = np.unique(freq[ok], return_index=True)
    if not freq.size:
        raise ScanFileError(f"{path}: the scan holds no levels")
    return Scan(data, freq, db[ok][first], step[ok][first])
