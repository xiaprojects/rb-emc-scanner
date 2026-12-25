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

"""One sweep, made by `rtl_power`, checked, and written to a file.

From the source of rtl_power 2.0.2, because it changes what may be believed:

- After a failed USB read it goes on with the OLD samples and only prints "dropped samples".
- When the tuner does not lock it goes on too, and logs whatever arrives. One such message
  is normal: setting the sample rate tunes to 0 Hz before the first hop.
- It repeats the last value of every row.
- `-g -10` means automatic gain, which would ruin every comparison.

So the range is swept in chunks, and a chunk with any of these faults is tried once more and
then left out as "not scanned". It is never stored as if it were a measurement.
"""

from __future__ import annotations

import math
import re
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from rbemc import __version__, scanfile, sdr
from rbemc.sdr import SdrError

__all__ = ["ScanStopped", "Setup", "Sweep", "chunks", "parse_csv", "power_command", "prepare",
           "run_scan", "sweep_fault"]

Hop = tuple[float, float, list[float]]


class ScanStopped(SdrError):
    """The scan was stopped by the user. Nothing was written."""


@dataclass(frozen=True)
class Setup:
    """The receiver, as a scan and the live view use it."""

    index: int
    info: sdr.DeviceInfo
    tuner: str
    gain_db: float
    gains_db: tuple[float, ...]


@dataclass
class Sweep:
    hops: list[Hop] = field(default_factory=list)
    failed: list[dict] = field(default_factory=list)


def chunks(ranges: list[tuple[float, float]], width: float) -> list[tuple[float, float]]:
    """Split ranges in MHz into equal parts no wider than `width`."""
    out = []
    for lo, hi in ranges:
        n = math.ceil((hi - lo) / width)
        edges = [lo + (hi - lo) * i / n for i in range(n + 1)]
        out += list(zip(edges[:-1], edges[1:], strict=True))
    return out


def parse_csv(text: str) -> list[Hop]:
    """rtl_power rows: date, time, Hz low, Hz high, Hz step, samples, level, level, ..."""
    hops = []
    for line in text.splitlines():
        if not line.strip():
            continue
        cells = line.split(",")
        try:
            low, step, samples = float(cells[2]), float(cells[4]), int(cells[5])
            levels = [float(c) for c in cells[6:-1]]        # the last one is a repeat
        except (IndexError, ValueError) as e:
            raise SdrError(f"rtl_power wrote a line that is not understood: {line[:80]!r}") from e
        if step <= 0 or samples <= 0 or not levels:
            raise SdrError(f"rtl_power wrote an empty measurement: {line[:80]!r}")
        hops.append((low, step, levels))
    return hops


def sweep_fault(stderr: str, rows: int, gain_db: float) -> str:
    """Why this output of rtl_power cannot be believed, or ""."""
    if "dropped samples" in stderr or "bad retune" in stderr:
        return "samples were lost on USB"
    unlocked = stderr.count("PLL not locked") + stderr.count("No valid PLL values")
    if unlocked > 1:
        return "the tuner did not lock"
    if "Failed to set tuner gain" in stderr or "Failed to enable manual gain" in stderr:
        return "the gain could not be set"
    gain = re.search(r"Tuner gain set to (-?[\d.]+) dB", stderr)
    if not gain or abs(float(gain.group(1)) - gain_db) > 0.05:
        return "the gain is not the one asked for"
    hops = re.search(r"Number of frequency hops: (\d+)", stderr)
    if not hops or int(hops.group(1)) != rows:
        return f"incomplete output, {rows} rows"
    return ""


def power_command(cfg: dict, index: int, gain_db: float, low_mhz: float, high_mhz: float,
                  seconds: int) -> list[str]:
    """rtl_power over one range, writing to its output every `seconds` until it is stopped."""
    s = cfg["scan"]
    command = [s["rtl_power"], "-d", str(index), "-g", f"{gain_db:.1f}",
               "-f", f"{round(low_mhz * 1e6)}:{round(high_mhz * 1e6)}:{round(s['bin_khz'] * 1e3)}",
               "-i", str(seconds), "-w", s["window"], "-c", f"{s['crop_percent']}%"]
    return command + (["-p", str(cfg["sdr"]["ppm"])] if cfg["sdr"]["ppm"] else [])


def _run(command: list[str], timeout: float,
         stop: threading.Event | None = None) -> tuple[int, str, str]:
    """Run rtl_power. However this ends, the process is gone and the receiver is free."""
    try:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, errors="replace")
    except OSError as e:
        raise SdrError(f"cannot run {command[0]} ({e.strerror}): sudo apt install rtl-sdr") from e
    end = time.monotonic() + timeout
    try:
        while True:
            try:
                left = max(0.0, end - time.monotonic())
                out, err = process.communicate(timeout=min(left, 0.25) if stop else left)
                return process.returncode, out, err
            except subprocess.TimeoutExpired as e:
                if stop and stop.is_set():
                    raise ScanStopped("the scan was stopped") from e
                if time.monotonic() >= end:
                    raise SdrError(f"rtl_power gave no result in {timeout:.0f} s: unplug the "
                                   "receiver, plug it in again and repeat") from e
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()


def sweep(cfg: dict, index: int, gain_db: float, ranges: list[tuple[float, float]],
          say: Callable[[str], None], stop: threading.Event | None = None,
          progress: Callable[[int, int, float, float], None] | None = None) -> Sweep:
    s = cfg["scan"]
    result = Sweep()
    parts = chunks(ranges, s["chunk_mhz"])
    for n, (lo, hi) in enumerate(parts, 1):
        say(f"  {n}/{len(parts)}  {lo:.1f} to {hi:.1f} MHz")
        if progress:
            progress(n, len(parts), lo, hi)
        command = [*power_command(cfg, index, gain_db, lo, hi, s["integration_s"]), "-1"]
        for _attempt in range(2):
            code, out, err = _run(command, timeout=3 * s["integration_s"] + 60, stop=stop)
            if code != 0:
                raise SdrError(f"rtl_power failed ({code}): " + " | ".join(err.split("\n")[-4:]))
            hops = parse_csv(out)
            fault = sweep_fault(err, len(hops), gain_db)
            if not fault:
                result.hops += hops
                break
            say(f"       {fault}")
        else:
            result.failed.append({"low_mhz": lo, "high_mhz": hi, "reason": fault})
    if not result.hops:
        raise SdrError("nothing could be scanned: " + result.failed[-1]["reason"])
    return result


def _strongest(hops: list[Hop], count: int = 3) -> list[float]:
    """Centres in Hz of the hops with most power, where clipping shows first."""
    def power(hop: Hop) -> float:
        levels = np.array(hop[2])
        levels = levels[np.isfinite(levels)]
        return float(np.sum(10 ** (levels / 10))) if levels.size else 0.0
    best = sorted(hops, key=power, reverse=True)[:count]
    return [low + step * len(levels) / 2 for low, step, levels in best]


def prepare(cfg: dict, say: Callable[[str], None] = print) -> Setup:
    """Find the receiver and the gain it will really use, and leave it free. Raises `SdrError`."""
    devices = sdr.list_devices()
    index, warning = sdr.resolve_device(cfg["sdr"], [d.serial for d in devices])
    if warning:
        say(f"warning: {warning}")
    info = devices[index]
    if info.is_blog_v4 and not sdr.driver_knows_v4():
        raise SdrError("this is an RTL-SDR Blog V4 with the stock librtlsdr, which receives "
                       "nothing usable from it: install the driver of RTL-SDR Blog")
    with sdr.Receiver(index) as receiver:
        tuner = receiver.tuner
        if tuner == "unknown":
            raise SdrError("librtlsdr does not recognise the tuner of this receiver")
        gains = receiver.gains_db()
    gain_db = sdr.snap_gain(cfg["sdr"]["gain_db"], gains)
    if gain_db == -10.0:
        raise SdrError("rtl_power takes a gain of -10 dB as automatic: choose another")
    return Setup(index, info, tuner, gain_db, tuple(gains))


def run_scan(cfg: dict, label: str, folder: Path, *, device: str | None = None,
             overwrite: bool = False, say: Callable[[str], None] = print,
             stop: threading.Event | None = None,
             progress: Callable[[int, int, float, float], None] | None = None) -> Path:
    """Sweep once and write `<label>.scan.json`. Raises `SdrError` or `ScanFileError`."""
    kind, device = scanfile.classify(label, device)
    path = scanfile.path_for(folder, label)
    if path.exists() and not overwrite:
        raise scanfile.ScanFileError(f"{path} exists: choose another label, or --force")
    antenna = "50 ohm load" if kind == "load" else cfg["scan"]["antenna"].strip()
    if not antenna:
        raise SdrError("say which antenna is on the receiver and where it is, for example "
                       "--antenna 'short whip, on the glareshield'")

    setup = prepare(cfg, say)
    index, info, tuner, gain_db = setup.index, setup.info, setup.tuner, setup.gain_db
    ranges = sdr.usable_ranges(cfg["scan"]["ranges_mhz"], tuner, info.is_blog_v4)
    if not ranges:
        raise SdrError(f"the {tuner} tuner reaches none of the configured ranges")

    started = datetime.now(UTC)
    say(f"{label}: {info.product or info.name}, {tuner} tuner, fixed gain {gain_db:g} dB")
    result = sweep(cfg, index, gain_db, ranges, say, stop, progress)

    clipping = None
    try:
        with sdr.Receiver(index) as receiver:
            measured = [(receiver.clipped_fraction(hz, gain_db), hz)
                        for hz in _strongest(result.hops)]
        worst, at_hz = max(measured)
        clipping = {"fraction": worst, "at_mhz": round(at_hz / 1e6, 3),
                    "overloaded": worst > cfg["scan"]["clip_limit"]}
    except SdrError as e:
        say(f"warning: clipping could not be checked: {e}")
    if clipping and clipping["overloaded"]:
        say(f"WARNING: the receiver is overloaded near {clipping['at_mhz']:.1f} MHz. It makes "
            "false signals. Lower --gain and repeat ALL the scans.")

    s = cfg["scan"]
    scanfile.save(path, {
        "tool": f"rb-emc-scanner {__version__}",
        "label": label, "kind": kind, "device": device,
        "started": started.isoformat(timespec="milliseconds"),
        "receiver": {"name": info.name, "manufacturer": info.manufacturer,
                     "product": info.product, "serial": info.serial, "tuner": tuner},
        "gain_db": gain_db, "antenna": antenna,
        "settings": {"ppm": cfg["sdr"]["ppm"], "bin_khz": s["bin_khz"], "window": s["window"],
                     "crop_percent": s["crop_percent"], "integration_s": s["integration_s"],
                     "chunk_mhz": s["chunk_mhz"], "ranges_mhz": s["ranges_mhz"]},
        "scanned_mhz": ranges, "failed": result.failed, "clipping": clipping,
    }, result.hops)
    say(f"written: {path}")
    return path
