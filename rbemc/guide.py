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

"""`rbemc guide`: the procedure for the builder, one step at a time."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from rbemc.procedure import steps
from rbemc.sdr import SdrError

__all__ = ["run_guide"]

INTRO = """\
This finds which of your devices makes radio interference. It only receives.

Before you start:
  - Take the aircraft outside, away from the hangar. Engine off, on battery.
  - Fix the receiver's antenna in one place in the cockpit. Do not move it until the end.
  - Run this on a laptop on its own battery, not on the RB-01: it could never be "off".
  - Note what is connected. Keep phones and tablets away.
  - Leave the receiver plugged in for ten minutes: its level moves while it warms up.
"""


def run_guide(scan: Callable[..., Path], compare: Callable[[list[Path]], int], *,
              ask: Callable[[str], str] = input, say: Callable[[str], None] = print) -> int:
    """`scan(label, device=None)` makes one scan, `compare(paths)` writes the report."""
    def scan_or_retry(label: str, device: str | None = None) -> Path:
        while True:
            try:
                return scan(label, device=device)
            except SdrError as e:
                say(f"The scan failed: {e}")
                if ask("Try this scan again? [Y/n] ").strip().lower().startswith("n"):
                    raise

    say(INTRO)
    devices: list[str] = []
    say("Name the devices to test, one per line. An empty line ends the list.")
    while name := ask(f"  device {len(devices) + 1}: ").strip():
        if name.lower() in (d.lower() for d in devices):
            say("  already in the list")
        else:
            devices.append(name)
    if not devices:
        say("No device, nothing to do.")
        return 1

    load = ask("Do you have a 50 ohm load for the receiver? It shows the receiver's own false "
               "signals. [y/N] ").strip().lower().startswith("y")
    paths: list[Path] = []
    for step in steps(devices, load):
        if step.label != "off-2":           # the second one follows at once, nothing changes
            ask(f"{step.ask} Then press Enter. ")
        paths.append(scan_or_retry(step.label, step.device))
    return compare(paths)
