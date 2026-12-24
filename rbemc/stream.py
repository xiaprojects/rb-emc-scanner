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
"""`rtl_power` left running on one band, one complete set of levels a second.

From the source of rtl_power 2.0.2: without `-1` it writes a row for each hop and flushes them
together at each interval, and one second is the shortest interval. It reports lost samples on its
error output before it writes the rows they are in, without saying which hop: so the whole second is
dropped, and never shown as a measurement.
"""

from __future__ import annotations

import os
import re
import selectors
import subprocess
import threading
import time
from dataclasses import dataclass, field

from rbemc.scan import Hop, Setup, parse_csv, power_command, sweep_fault
from rbemc.sdr import SdrError

__all__ = ["Second", "Stream"]


@dataclass
class Second:
    hops: list[Hop] = field(default_factory=list)
    fault: str = ""                 # why this second cannot be believed


class Stream:
    """Use it in a `with` block: leaving it stops rtl_power and frees the receiver."""

    def __init__(self, cfg: dict, setup: Setup, low_mhz: float, high_mhz: float):
        self._gain = setup.gain_db
        command = power_command(cfg, setup.index, setup.gain_db, low_mhz, high_mhz, 1)
        try:
            self._process = subprocess.Popen(command, stdin=subprocess.DEVNULL, bufsize=0,
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            raise SdrError(f"cannot run {command[0]} ({e.strerror}): sudo apt install "
                           "rtl-sdr") from e
        self._out, self._err = self._process.stdout.fileno(), self._process.stderr.fileno()
        os.set_blocking(self._out, False)
        os.set_blocking(self._err, False)
        self._wait = selectors.DefaultSelector()
        self._wait.register(self._out, selectors.EVENT_READ)
        self._text = b""            # output not yet split into lines
        self._rows: list[Hop] = []
        self._messages = ""         # error output since the last set
        self._header = ""           # what a set without a fault had at the start
        self._hops = 0

    def __enter__(self) -> Stream:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        self._wait.close()
        if self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()
        self._process.stdout.close()
        self._process.stderr.close()

    @staticmethod
    def _take(fd: int) -> bytes | None:
        """What is waiting: b"" when nothing is, None at the end."""
        got = b""
        while True:
            try:
                part = os.read(fd, 65536)
            except BlockingIOError:
                return got
            if not part:
                return got or None
            got += part

    def read(self, timeout: float, stop: threading.Event | None = None) -> Second | None:
        """The next second, or None when none came in time. Raises `SdrError` at the end."""
        end = time.monotonic() + timeout
        while True:
            if done := self._complete():
                return done
            left = end - time.monotonic()
            if left <= 0 or (stop and stop.is_set()):
                return None
            self._wait.select(min(left, 0.2))
            out = self._take(self._out)
            # After the rows: the messages about them were written before them.
            self._messages = (self._messages + (self._take(self._err) or b"").decode(
                errors="replace"))[-100_000:]
            self._text += out or b""
            if out is None:
                if done := self._complete():
                    return done
                lines = [x for x in self._messages.splitlines() if x.strip()]
                raise SdrError("rtl_power ended: " + (" | ".join(lines[-3:]) or "no message"))

    def _complete(self) -> Second | None:
        if not self._hops and (m := re.search(r"Number of frequency hops: (\d+)",
                                              self._messages)):
            self._hops = int(m.group(1))
        while self._hops and b"\n" in self._text:
            line, self._text = self._text.split(b"\n", 1)
            try:
                rows = parse_csv(line.decode(errors="replace"))
            except SdrError:
                self._messages += "\nbad retune"        # an unreadable row spoils its second
                continue
            if rows and self._rows and rows[0][0] <= self._rows[-1][0]:
                self._rows = rows                       # a set that was never completed
                self._messages += "\ndropped samples"
            else:
                self._rows += rows
            if len(self._rows) == self._hops:
                return self._judge()
        return None

    def _judge(self) -> Second:
        hops, self._rows = self._rows, []
        fault = sweep_fault(self._header + self._messages, len(hops), self._gain)
        self._messages = ""
        if "gain" not in fault:
            # From now on one more "PLL not locked" is one too many: the normal one has been.
            self._header = (f"Number of frequency hops: {self._hops}\nTuner gain set to "
                            f"{self._gain:.2f} dB.\nPLL not locked\n")
        return Second([], fault) if fault else Second(hops)
