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

"""Synthetic scans, a fake librtlsdr and a fake rtl_power. No receiver needed."""

import ctypes
import json
import math
import stat
import sys
from pathlib import Path

import numpy as np
import pytest

from rbemc import config, scanfile, sdr

STEP = 10_850.0
RANGES = ((24, 1000), (1085, 1095), (1560, 1590))
SHIPPED = config.load(config.SHIPPED_PATH)

FAKE_RTL_POWER = '''#!{python}
"""Behaves like rtl_power 2.0.2 for one range. The fault comes from a file beside it."""
import json, os, random, sys, time
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
with open(os.path.join(here, "calls"), "a") as f:
    f.write(json.dumps(args) + "\\n")
with open(os.path.join(here, "pid"), "w") as f:
    f.write(str(os.getpid()))
opt = {{a: args[i + 1] for i, a in enumerate(args[:-1]) if a.startswith("-")}}
lo, hi, step = map(int, opt["-f"].split(":"))
mode, only_from = open(os.path.join(here, "mode")).read().split()
if lo < float(only_from) * 1e6:
    mode = "ok"
if mode == "once":
    open(os.path.join(here, "mode"), "w").write("ok 0")
    mode = "dropped"
err = sys.stderr.write
if mode == "busy":
    err("Failed to open rtlsdr device #0.\\n"); sys.exit(1)
if mode == "hang":
    time.sleep(600)
hops = -(-(hi - lo) // 2_000_000)
seen = (hi - lo) / hops
bins = -(-int(seen) // step)
err("Number of frequency hops: %d\\n" % hops)
if mode != "nogain":
    err("Tuner gain set to %.2f dB.\\n" % float(opt["-g"]))
err("[R82XX] PLL not locked!\\n" * (3 if mode == "unlocked" else 1))
if mode == "dropped":
    err("Error: dropped samples.\\n")
if mode == "garbage":
    print("nonsense"); sys.exit(0)
def rows(add=()):
    for h in range(hops - (mode == "short")):
        low = lo + h * seen
        v = []
        for b in range(bins):
            at = (low + b * seen / bins) / 1e6
            v.append("%.2f" % (random.gauss(-60, .2)
                               + sum(d for a, z, d in add if a <= at <= z)))
        v.append("99.00")   # the real one repeats the last value: this must never be read
        print("2026-01-01, 00:00:00, %d, %d, %.2f, 512, %s"
              % (low, low + seen, seen / bins, ", ".join(v)))
    sys.stdout.flush()
if "-1" not in args:        # it streams: a set at each interval, faster here to save time
    pace = float(os.environ.get("FAKE_PACE", "0.05"))
    while True:
        time.sleep(pace)
        mode = open(os.path.join(here, "mode")).read().split()[0]
        noise = os.path.join(here, "noise")
        if mode == "silent":
            continue
        if mode == "gone":
            err("Error: dropped samples.\\nusb gone\\n"); sys.exit(1)
        if mode == "dropped":
            err("Error: dropped samples.\\n")
        if mode == "unlocked":
            err("[R82XX] PLL not locked!\\n")
        rows(json.load(open(noise)) if os.path.exists(noise) else ())
time.sleep(float(os.environ.get("FAKE_SCAN", "0")))
noise = os.path.join(here, "noise")
rows(json.load(open(noise)) if os.path.exists(noise) else ())
err("\\nUser cancel, exiting...\\n")
'''


class FakeLib:
    """The calls of librtlsdr that sdr.py uses."""

    def __init__(self):
        self.devices = [("Generic", "Realtek", "RTL2838", "A1")]
        self.tuner = 5
        self.gains = [0, 87, 207, 328, 496]
        self.sample = 128
        self.open_rc = 0
        self.read_rc = 0
        self.opened = self.closed = 0

    def rtlsdr_get_device_count(self):
        return len(self.devices)

    def rtlsdr_get_device_name(self, i):
        return self.devices[i][0].encode()

    def rtlsdr_get_device_usb_strings(self, i, *fields):
        for buffer, text in zip(fields, self.devices[i][1:], strict=True):
            buffer.value = text.encode()
        return 0

    def rtlsdr_open(self, _dev, _index):
        if self.open_rc == 0:
            self.opened += 1
        return self.open_rc

    def rtlsdr_close(self, _dev):
        self.closed += 1

    def rtlsdr_get_tuner_type(self, _dev):
        return self.tuner

    def rtlsdr_get_tuner_gains(self, _dev, out):
        if out is not None:
            out[:] = self.gains
        return len(self.gains)

    def rtlsdr_read_sync(self, _dev, buffer, size, got):
        ctypes.memset(buffer, self.sample, size)
        got._obj.value = size
        return self.read_rc

    def _ok(self, *_args):
        return 0

    rtlsdr_set_sample_rate = rtlsdr_set_center_freq = rtlsdr_reset_buffer = _ok
    rtlsdr_set_tuner_gain_mode = rtlsdr_set_tuner_gain = _ok


@pytest.fixture
def lib(monkeypatch):
    fake = FakeLib()
    monkeypatch.setattr(sdr, "_load", lambda: fake)
    return fake


class FakePower:
    def __init__(self, folder: Path):
        self.folder = folder
        self.path = folder / "rtl_power"
        self.path.write_text(FAKE_RTL_POWER.format(python=sys.executable))
        self.path.chmod(self.path.stat().st_mode | stat.S_IXUSR)
        self.set("ok")

    def set(self, mode: str, from_mhz: float = 0) -> None:
        (self.folder / "mode").write_text(f"{mode} {from_mhz}")

    def noise(self, *added) -> None:
        """What a device adds from now on: (from MHz, to MHz, dB)."""
        tmp = self.folder / "noise.tmp"
        tmp.write_text(json.dumps(added))
        tmp.replace(self.folder / "noise")

    def calls(self) -> list[list[str]]:
        file = self.folder / "calls"
        return [json.loads(x) for x in file.read_text().splitlines()] if file.exists() else []

    def pid(self) -> int:
        return int((self.folder / "pid").read_text())


@pytest.fixture
def power(tmp_path):
    folder = tmp_path / "bin"
    folder.mkdir()
    return FakePower(folder)


@pytest.fixture
def cfg(power):
    data = json.loads(json.dumps(SHIPPED))
    data["scan"] |= {"rtl_power": str(power.path), "antenna": "whip on the glareshield",
                     "integration_s": 1}
    return data


def carrier(freq, mhz, db):
    """A line as the window spreads it: the peak and a few weaker neighbours."""
    away = np.abs(freq - mhz * 1e6) / STEP
    return np.where(away <= 4, db - 5 * away ** 2, -np.inf)


@pytest.fixture
def make_scan():
    """make_scan(label, lines=[(MHz, dB)], wide=[(lo, hi, dB)], ...): one synthetic scan, with
    the same noise statistics and the same radio stations every time."""
    count = [0]

    def build(label, lines=(), wide=(), *, stations=((98.1, 40), (105.5, 35)), ranges=RANGES,
              drift=0.0, device=None, noise=0.2, clipping=None, **meta):
        count[0] += 1
        rng = np.random.default_rng(count[0])
        freq = np.concatenate([np.arange(lo * 1e6 + STEP / 2, hi * 1e6, STEP)
                               for lo, hi in ranges])
        floor = -60 + 2 * np.sin(freq / 40e6)
        extra = np.full(freq.size, -np.inf)
        for mhz, db in [*stations, *lines]:
            extra = np.maximum(extra, carrier(freq, mhz, db))
        added = 10 * np.log10(1 + 10 ** (extra / 10))
        for lo, hi, db in wide:
            added = added + np.where((freq >= lo * 1e6) & (freq <= hi * 1e6), db, 0)
        kind, name = scanfile.classify(label, device)
        data = {
            "format": 1, "label": label, "kind": kind, "device": name,
            "started": f"2026-01-01T10:{count[0]:02d}:00.000+00:00",
            "receiver": {"name": "Generic", "serial": "A1", "tuner": "R820T", "product": "X"},
            "gain_db": 32.8, "antenna": "50 ohm load" if kind == "load" else "whip",
            "settings": {"ppm": 0, "bin_khz": 12.5, "window": "blackman-harris",
                         "crop_percent": 25, "integration_s": 10, "chunk_mhz": 100,
                         "ranges_mhz": [list(r) for r in RANGES]},
            "failed": [],
            "clipping": clipping or {"fraction": 0.0, "at_mhz": 98.1, "overloaded": False},
        } | meta
        db = floor + drift + added + rng.normal(0, noise, freq.size)
        return scanfile.Scan(data, np.rint(freq).astype(np.int64), db, np.full(freq.size, STEP))

    return build


def store(scan, folder: Path) -> Path:
    """Write a synthetic scan the way scan.py does, one hop for each stretch."""
    cuts = [0, *(np.flatnonzero(np.diff(scan.freq) > 3 * STEP) + 1).tolist(), scan.freq.size]
    hops = [(float(scan.freq[a]), STEP, scan.db[a:b].tolist())
            for a, b in zip(cuts[:-1], cuts[1:], strict=True)]
    assert all(math.isfinite(h[0]) for h in hops)
    path = scanfile.path_for(folder, scan.label)
    scanfile.save(path, scan.meta, hops)
    return path
