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

"""The receiver: which one, what it can reach, and a short capture to look for clipping.

Adapted from rb-sdr-radio `sdr.py`: the same ctypes binding and the same rules for choosing
a dongle. The sweep itself is made by `rtl_power` (see scan.py). This opens the dongle only
before and after it, because `rtl_power` reports neither the tuner nor clipping.
"""

from __future__ import annotations

import ctypes
import ctypes.util
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

__all__ = ["SdrError", "DeviceInfo", "Receiver", "TUNER_NAMES", "TUNER_RANGES_MHZ",
           "list_devices", "resolve_device", "snap_gain", "usable_ranges"]


class SdrError(RuntimeError):
    """The receiver could not be found, opened, configured or read."""


@dataclass(frozen=True)
class DeviceInfo:
    index: int
    name: str
    manufacturer: str
    product: str
    serial: str

    @property
    def is_blog_v4(self) -> bool:
        return self.manufacturer == "RTLSDRBlog" and self.product == "Blog V4"


#: librtlsdr's `enum rtlsdr_tuner`. An R820T2 and an R860 report as R820T.
TUNER_NAMES = {0: "unknown", 1: "E4000", 2: "FC0012", 3: "FC0013",
               4: "FC2580", 5: "R820T", 6: "R828D"}

#: Commonly published ranges, not limits measured on each dongle. rtl_power also gives
#: numbers outside them, and they mean nothing.
TUNER_RANGES_MHZ = {
    "E4000": ((52, 1100), (1250, 2200)),
    "FC0012": ((22, 948),),
    "FC0013": ((22, 1100),),
    "FC2580": ((146, 308), (438, 924)),
    "R820T": ((24, 1766),),
    "R828D": ((24, 1766),),
}
#: The V4 has an upconverter in front of its R828D, which only the vendor's driver uses.
BLOG_V4_RANGES_MHZ = ((0.5, 1766),)


def usable_ranges(wanted: Sequence[Sequence[float]], tuner: str,
                  blog_v4: bool = False) -> list[tuple[float, float]]:
    """The part of the wanted ranges, in MHz, that this tuner reaches."""
    reach = BLOG_V4_RANGES_MHZ if blog_v4 else TUNER_RANGES_MHZ.get(tuner, ())
    cut = [(max(lo, a), min(hi, b)) for lo, hi in wanted for a, b in reach]
    return [(lo, hi) for lo, hi in cut if hi - lo >= 3]


def resolve_device(cfg_sdr: dict, serials: Sequence[str]) -> tuple[int, str]:
    """Pick the dongle: (index, warning). A wrong serial never falls back to an index."""
    want = cfg_sdr["device_serial"].strip()
    n = len(serials)
    if n == 0:
        raise SdrError("no RTL-SDR receiver found")
    if want:
        matches = [i for i, s in enumerate(serials) if s == want]
        if not matches:
            raise SdrError(f"no RTL-SDR with serial {want!r}; present: "
                           + ", ".join(s or "<no serial>" for s in serials))
        if len(matches) > 1:
            raise SdrError(f"{len(matches)} RTL-SDRs share serial {want!r}: unplug the others")
        return matches[0], ""
    index = cfg_sdr["device_index"]
    if index >= n:
        raise SdrError(f"device index {index}, but {n} RTL-SDR(s) present (valid 0..{n - 1})")
    warning = ""
    if n > 1:
        warning = (f"{n} RTL-SDRs present: using index {index}. The order can change, so set "
                   "device_serial or unplug the others.")
    return index, warning


def snap_gain(requested_db: float, supported_db: Sequence[float]) -> float:
    """The nearest gain the tuner really has. librtlsdr would round without saying so."""
    if not supported_db:
        raise SdrError("the tuner lists no gains, so its gain cannot be fixed")
    return float(min(supported_db, key=lambda g: (abs(g - requested_db), g)))


# -- librtlsdr ------------------------------------------------------------- #

_handle = ctypes.c_void_p
_lib: ctypes.CDLL | None = None

_i, _u, _p = ctypes.c_int, ctypes.c_uint32, _handle
SIGNATURES = {
    "rtlsdr_get_device_count": (_u, ()),
    "rtlsdr_get_device_name": (ctypes.c_char_p, (_u,)),
    "rtlsdr_get_device_usb_strings": (_i, (_u, ctypes.c_char_p, ctypes.c_char_p,
                                           ctypes.c_char_p)),
    "rtlsdr_open": (_i, (ctypes.POINTER(_p), _u)),
    "rtlsdr_close": (_i, (_p,)),
    "rtlsdr_set_sample_rate": (_i, (_p, _u)),
    "rtlsdr_set_center_freq": (_i, (_p, _u)),
    "rtlsdr_get_tuner_type": (_i, (_p,)),
    "rtlsdr_get_tuner_gains": (_i, (_p, ctypes.POINTER(_i))),
    "rtlsdr_set_tuner_gain_mode": (_i, (_p, _i)),
    "rtlsdr_set_tuner_gain": (_i, (_p, _i)),
    "rtlsdr_reset_buffer": (_i, (_p,)),
    "rtlsdr_read_sync": (_i, (_p, ctypes.c_void_p, _i, ctypes.POINTER(_i))),
}


def _load() -> ctypes.CDLL:
    """Load librtlsdr once and declare every call used. Raises `SdrError`."""
    global _lib
    if _lib is None:
        path = ctypes.util.find_library("rtlsdr") or "librtlsdr.so.0"
        try:
            lib = ctypes.CDLL(path)
        except OSError as e:
            raise SdrError(f"cannot load librtlsdr ({e}): sudo apt install rtl-sdr") from e
        for name, (restype, argtypes) in SIGNATURES.items():
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = restype, argtypes
        _lib = lib
    return _lib


def driver_knows_v4() -> bool:
    """Whether the loaded librtlsdr is the vendor's one. The stock one seems to tune a V4 and
    delivers nothing usable, without an error (rb-vor O7)."""
    _load()
    try:
        maps = Path("/proc/self/maps").read_text()
        paths = {line.split(maxsplit=5)[5] for line in maps.splitlines() if "librtlsdr" in line}
        return any(b"Blog V4" in Path(p).read_bytes() for p in paths)
    except OSError:
        return False


def list_devices() -> list[DeviceInfo]:
    """Every RTL-SDR present, position == device index."""
    lib = _load()
    found = []
    for i in range(lib.rtlsdr_get_device_count()):
        fields = [ctypes.create_string_buffer(256) for _ in range(3)]
        rc = lib.rtlsdr_get_device_usb_strings(i, *fields)
        vendor, product, serial = ("", "", "") if rc else (
            f.value.decode("ascii", "replace").strip() for f in fields)
        name = (lib.rtlsdr_get_device_name(i) or b"").decode("ascii", "replace")
        found.append(DeviceInfo(i, name, vendor, product, serial))
    return found


class Receiver:
    """One open dongle, for use in a `with` block: leaving it gives the USB device back."""

    CAPTURE_RATE_HZ = 2_400_000
    CAPTURE_BYTES = 262_144

    def __init__(self, index: int):
        self._lib = _load()
        self._dev = _handle()
        rc = self._lib.rtlsdr_open(ctypes.byref(self._dev), index)
        if rc != 0:
            raise SdrError(f"cannot open RTL-SDR {index} (error {rc}): another program uses it "
                           "(on an RB-01: stratux, rb-vor, rb-sdr-radio; stop them first), or "
                           "the kernel DVB driver holds it")
        self._open = True
        self.tuner = TUNER_NAMES.get(self._lib.rtlsdr_get_tuner_type(self._dev), "unknown")

    def __enter__(self) -> Receiver:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        if self._open:
            self._open = False
            self._lib.rtlsdr_close(self._dev)

    def _check(self, what: str, rc: int) -> None:
        if rc < 0:
            raise SdrError(f"{what} failed (error {rc})")

    def gains_db(self) -> list[float]:
        count = self._lib.rtlsdr_get_tuner_gains(self._dev, None)
        if count <= 0:
            return []
        tenths = (ctypes.c_int * count)()
        self._lib.rtlsdr_get_tuner_gains(self._dev, tenths)
        return [g / 10.0 for g in tenths]

    def clipped_fraction(self, hz: float, gain_db: float) -> float:
        """The share of samples at either end of the 8-bit range, tuned to `hz`."""
        lib, dev = self._lib, self._dev
        self._check("set sample rate", lib.rtlsdr_set_sample_rate(dev, self.CAPTURE_RATE_HZ))
        self._check("set manual gain", lib.rtlsdr_set_tuner_gain_mode(dev, 1))
        self._check("set gain", lib.rtlsdr_set_tuner_gain(dev, round(gain_db * 10)))
        self._check("tune", lib.rtlsdr_set_center_freq(dev, int(hz)))
        self._check("reset buffer", lib.rtlsdr_reset_buffer(dev))
        raw = np.empty(self.CAPTURE_BYTES, dtype=np.uint8)
        got = ctypes.c_int(0)
        for _ in range(2):                      # the first one holds the settling
            rc = lib.rtlsdr_read_sync(dev, raw.ctypes.data_as(ctypes.c_void_p), raw.size,
                                      ctypes.byref(got))
            if rc != 0 or got.value != raw.size:
                raise SdrError(f"read failed (error {rc}, {got.value} bytes)")
        return float(np.mean((raw == 0) | (raw == 255)))
