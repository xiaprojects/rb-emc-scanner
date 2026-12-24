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
"""The procedure of a session, as a list of steps. The terminal guide and the web page both follow
it, so they cannot ask for different things."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = ["ALL", "Step", "steps"]

ALL = "all together"


@dataclass(frozen=True)
class Step:
    label: str
    device: str | None              # None: a scan with no device on
    title: str
    ask: str                        # what to do before it


def _label(device: str, used: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", device.lower()).strip("-") or "device"
    if base in ("off", "load") or base.startswith(("off-", "load-")):
        base = f"device-{base}"
    label, n = base, 2
    while label in used:
        label, n = f"{base}-{n}", n + 1
    used.add(label)
    return label


def steps(devices: Sequence[str], load: bool) -> list[Step]:
    """Every scan of a session, in order. `load`: with a 50 ohm load for the receiver."""
    used: set[str] = set()
    out = []
    if load:
        out.append(Step("load-1", None, "Receiver alone, with a 50 ohm load",
                        "Put the load in place of the antenna."))
    out.append(Step("off-1", None, "Everything off",
                    "Put the antenna in its place. Switch EVERYTHING off."))
    out.append(Step("off-2", None, "Everything off, a second time",
                    "Leave everything off and touch nothing."))
    out += [Step(_label(d, used), d, f"Only {d}",
                 f"Switch on ONLY {d} and wait until it has started.") for d in devices]
    if len(devices) > 1:
        out.append(Step(_label(ALL, used), ALL, "All together",
                        "Switch on ALL the devices together and wait."))
    out.append(Step("off-3", None, "Everything off again", "Switch EVERYTHING off again."))
    return out
