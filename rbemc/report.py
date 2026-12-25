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

"""The report: text for the terminal, one HTML page that works offline, CSV and JSON.

It says what a device added, relative to the scan with everything off, and nothing about any
limit. An empty report must not read as good news, so what was not scanned, and how small an
increase could have been seen, are always part of it.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import asdict
from html import escape
from pathlib import Path

from rbemc import __version__
from rbemc.bands import BANDS
from rbemc.compare import Comparison, Finding

__all__ = ["LIMITS", "NOTHING", "advice", "as_csv", "as_html", "as_json", "as_table", "as_text",
           "gap_lines", "write"]

LIMITS = (
    "Levels are relative: dB above the scan with everything off, on this aircraft, with this "
    "receiver and this antenna. They are not field strengths and say nothing about any limit or "
    "standard.",
    "A device can also disturb in ways this scan does not see: below the scanned range, through "
    "the wiring, for moments shorter than the scan, or under a strong broadcast station.",
    "For GPS it finds interferers. It does not show the health of the GPS reception.",
)
NOTHING = ("No increase was found in what was scanned. This does not show that there is no "
           "interference: see what was not scanned and the smallest increase each band could "
           "show.")
TRY = (
    ("line", "A single line, or a regular series of lines, usually comes from a clock, a display "
             "or a data cable. Try a ferrite on the display, USB or HDMI cable, close to the "
             "device, then a shielded or shorter cable."),
    ("wide", "Wide noise usually comes from a switching supply. Try another supply, then a "
             "ferrite or a filter on its input and output wires."),
    ("", "Move the device and its cables away from the antenna that suffers, and route them "
         "apart from its coaxial cable."),
    ("", "Change one thing at a time, and scan again after each change."),
)
_COLUMNS = ("device", "band", "peak_mhz", "increase_db", "typical_db", "shape", "low_mhz",
            "high_mhz", "comb_khz", "receiver_spur", "emergency")
_HTML_ROWS = 200


def _note(f: Finding) -> str:
    notes = []
    if f.emergency:
        notes.append("covers 121.5 MHz emergency")
    if f.comb_khz:
        notes.append(f"one of a series about every {f.comb_khz:.0f} kHz")
    if f.receiver_spur:
        notes.append("probably made by the receiver itself")
    return ", ".join(notes)


def _sentence(f: Finding) -> str:
    where = f"at {f.peak_mhz:.3f} MHz"
    if f.shape != "line":
        where += f", {f.shape} from {f.low_mhz:.3f} to {f.high_mhz:.3f} MHz"
    note = _note(f)
    return (f"{f.device} adds {f.increase_db:.1f} dB {where} ({f.band or 'outside the bands'})"
            + (f"; {note}" if note else ""))


def gap_lines(c: Comparison) -> list[str]:
    return [f"{g.low_mhz:g} to {g.high_mhz:g} MHz"
            + (f" (only for: {', '.join(g.devices)})" if g.devices else "")
            + (" - switching supplies are often strongest here"
               if g.low_mhz == 0 and g.high_mhz > 1 else "") for g in c.gaps]


def advice(c: Comparison) -> list[str]:
    shapes = " ".join(f.shape for f in c.findings if not f.receiver_spur)
    return [text for word, text in TRY if word in shapes] if shapes else []


def _setup(c: Comparison) -> str:
    s = c.setup
    return (f"{s['receiver']}, {s['tuner']} tuner, fixed gain {s['gain_db']:g} dB, antenna: "
            f"{s['antenna']}. Scans: {', '.join(s['scans'])}.")


def as_text(c: Comparison) -> str:
    out = [f"Devices compared: {', '.join(c.devices)}", _setup(c), ""]
    out += [f"WARNING: {w}" for w in c.warnings]
    if c.worst:
        out += ["", "Worst in the aircraft bands"]
        out += [f"  {n}. {_sentence(f)}" for n, f in enumerate(c.worst, 1)]
    elif c.findings:
        out += ["", "No increase was found in the aircraft bands that were scanned."]
    else:
        out += ["", NOTHING]
    if c.findings:
        out.append(f"\n{len(c.findings)} finding(s) in all: the full list is in the files.")
    out += ["", "Bands, most serious first (smallest increase it could show)"]
    out += [f"  {b.name:18s} scanned: {b.scanned:7s}"
            + (f" {b.smallest_db:.1f} dB" if b.smallest_db is not None else "") for b in c.bands]
    out += ["", "NOT scanned", *(f"  {line}" for line in gap_lines(c) or ["nothing is missing"])]
    if tips := advice(c):
        out += ["", "Things to try", *(f"  - {a}" for a in tips)]
    out += ["", *LIMITS]
    return "\n".join(out) + "\n"


def as_json(c: Comparison) -> str:
    data = {"format": 1, "tool": f"rb-emc-scanner {__version__}",
            "levels": "dB above the scan with everything off", "limits": LIMITS, **asdict(c)}
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def as_csv(c: Comparison) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(_COLUMNS)
    for f in c.findings:
        row = asdict(f)
        writer.writerow(["" if row[k] is None else row[k] for k in _COLUMNS])
    return out.getvalue()


def as_table(c: Comparison) -> list[dict]:
    """Bands against devices, for the web page. A cell without a finding says what is known:
    "under" some level, "partly" scanned, or "no", not scanned at all."""
    out = []
    for band, view in zip(BANDS, c.bands, strict=True):
        cells = []
        for device in c.devices:
            holes = [(max(g.low_mhz, band.low_mhz), min(g.high_mhz, band.high_mhz))
                     for g in c.gaps if not g.devices or device in g.devices]
            missing = sum(hi - lo for lo, hi in holes if hi > lo)
            scanned = ("yes" if missing <= 0 else
                       "no" if missing >= 0.99 * (band.high_mhz - band.low_mhz) else "partly")
            own = [f for f in c.findings
                   if f.device == device and f.band == band.name and not f.receiver_spur]
            best = max(own, key=lambda f: f.increase_db, default=None)
            cells.append({"device": device, "scanned": scanned, "under_db": view.smallest_db,
                          "finding": asdict(best) if best else None, "findings": len(own)})
        out.append({"band": band.name, "who": band.who, "cells": cells})
    return out


_STYLE = """
:root{color-scheme:light dark}
body{font:16px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem}
h1{font-size:1.6rem}h2{font-size:1.2rem;margin-top:2rem}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:.35rem .6rem;border-bottom:1px solid #8886;vertical-align:top}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.warn{border-left:4px solid #c70;padding:.2rem .8rem;margin:.5rem 0}
.quiet{opacity:.75}
"""


def _table(head: list[tuple[str, bool]], rows: list[list[str]]) -> str:
    def cell(tag: str, text: str, number: bool) -> str:
        return f"<{tag}{' class=n' if number else ''}>{escape(text)}</{tag}>"
    numbers = [number for _, number in head]
    body = "".join("<tr>" + "".join(cell("td", t, n) for t, n in zip(row, numbers, strict=True))
                   + "</tr>\n" for row in rows)
    return ("<div class=scroll><table><tr>" + "".join(cell("th", t, n) for t, n in head)
            + f"</tr>\n{body}</table></div>")


def _finding_table(findings: list[Finding]) -> str:
    head = [("Device", False), ("Band", False), ("Peak, MHz", True), ("Increase, dB", True),
            ("Shape", False), ("From - to, MHz", True), ("Note", False)]
    return _table(head, [[f.device, f.band or "outside", f"{f.peak_mhz:.3f}",
                          f"+{f.increase_db:.1f}", f.shape, f"{f.low_mhz:.3f} - {f.high_mhz:.3f}",
                          _note(f)] for f in findings])


def _list(lines: list[str] | tuple[str, ...]) -> str:
    return "<ul>" + "".join(f"<li>{escape(line)}</li>" for line in lines) + "</ul>"


def as_html(c: Comparison) -> str:
    parts = ["<!DOCTYPE html><html lang=en><meta charset=utf-8>",
             "<meta name=viewport content='width=device-width,initial-scale=1'>",
             f"<title>Interference report</title><style>{_STYLE}</style>",
             "<h1>What each device adds to the radio noise</h1>",
             f"<p>Devices compared: {escape(', '.join(c.devices))}.<br>"
             f"<span class=quiet>{escape(_setup(c))}</span></p>"]
    parts += [f"<p class=warn>{escape(w)}</p>" for w in c.warnings]
    parts.append("<h2>Worst in the aircraft bands</h2>")
    if c.worst:
        parts.append(_finding_table(c.worst))
    elif c.findings:
        parts.append("<p>No increase was found in the aircraft bands that were scanned.</p>")
    else:
        parts.append(f"<p>{escape(NOTHING)}</p>")
    parts.append("<h2>Not scanned</h2>" + _list(gap_lines(c) or ["Nothing is missing."]))
    parts.append("<h2>Bands, most serious first</h2>" + _table(
        [("Band", False), ("Who suffers", False), ("Scanned", False),
         ("Smallest increase it could show, dB", True)],
        [[b.name, b.who, b.scanned, "" if b.smallest_db is None else f"{b.smallest_db:.1f}"]
         for b in c.bands]))
    if tips := advice(c):
        parts.append("<h2>Things to try</h2>" + _list(tips))
    if c.findings:
        parts.append("<h2>All findings</h2>")
        if len(c.findings) > _HTML_ROWS:
            parts.append(f"<p>The first {_HTML_ROWS} of {len(c.findings)}. The CSV file has them "
                         "all.</p>")
        parts.append(_finding_table(c.findings[:_HTML_ROWS]))
    parts.append("<h2>What this report is not</h2>" + _list(LIMITS))
    parts.append(f"<p class=quiet>rb-emc-scanner {__version__}</p></html>")
    return "\n".join(parts) + "\n"


def write(c: Comparison, folder: Path, name: str = "report") -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for suffix, render in ((".html", as_html), (".csv", as_csv), (".json", as_json)):
        path = folder / f"{name}{suffix}"
        path.write_text(render(c), encoding="utf-8")
        paths.append(path)
    return paths
