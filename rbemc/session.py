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
"""One session of the web page: the only owner of the receiver.

It is idle, live on one band, or scanning. Whatever starts, stops what ran before, except that
nothing interrupts a scan but the builder. Every page gets the same state and the same seconds, and
a value is sent once: a page that hears nothing for three seconds shows none (see web/app.js).
"""

from __future__ import annotations

import copy
import queue
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import numpy as np

from rbemc import live, report, scanfile, sdr
from rbemc.bands import BANDS
from rbemc.compare import Comparison, compare
from rbemc.procedure import ALL, Step, steps
from rbemc.scan import ScanStopped, Setup, prepare, run_scan
from rbemc.sdr import SdrError
from rbemc.stream import Stream

__all__ = ["Busy", "Session"]

HISTORY = 60                        # seconds kept for a page that opens later
NO_PAGE_S = 30.0                    # live stops after this long without a page
SILENCE_S = 15.0                    # without a second from rtl_power, live gives up
_TEXT = 80                          # characters of a name, a mark or an antenna


class Busy(RuntimeError):
    """Not possible while a scan runs, or not in this state."""


def _clean(text: object, what: str) -> str:
    if not isinstance(text, str) or not (text := " ".join(text.split())):
        raise ValueError(f"{what} is empty")
    if len(text) > _TEXT or not text.isprintable():
        raise ValueError(f"{what} is too long, or not plain text")
    return text


class Session:
    def __init__(self, cfg: dict, folder: Path):
        self._cfg = copy.deepcopy(cfg)
        self.folder = folder
        self._command = threading.RLock()       # one command at a time
        self._lock = threading.RLock()          # the fields below
        self._pages: set[queue.Queue] = set()
        self._no_page_since = time.monotonic()
        self._job: threading.Thread | None = None
        self._stop = threading.Event()
        self._closed = False

        self._mode = "idle"
        self._message = ""
        self._setup: Setup | None = None
        self._band = 0
        self._live: dict = {}
        self._references: dict[tuple, dict] = {}
        self._history: deque[dict] = deque(maxlen=HISTORY)
        self._seq = 0
        self._marks: list[dict] = []
        self._spots: list[dict] = []
        self._watch: float | None = None
        self._scan: dict | None = None
        self._devices: list[str] = []
        self._load = False
        self._result: tuple[object, Comparison] | None = None
        self._resume()

    def _resume(self) -> None:
        """Go on with the scans that are in the folder already."""
        for scan in sorted(self._scans(), key=lambda s: s.meta["started"]):
            name = scan.meta["device"]
            if scan.kind == "device" and name != ALL and name not in self._devices:
                self._devices.append(name)
            if scan.kind == "load":
                self._load = True
            elif not self._cfg["scan"]["antenna"].strip():
                self._cfg["scan"]["antenna"] = scan.meta["antenna"]

    def _scans(self) -> list[scanfile.Scan]:
        return [scanfile.load(p) for p in sorted(self.folder.glob(f"*{scanfile.SUFFIX}"))]

    # -- pages ---------------------------------------------------------------- #

    def join(self) -> queue.Queue:
        """A page opened: a queue of (event, data), starting with everything it needs."""
        q: queue.Queue = queue.Queue(maxsize=100)
        with self._lock:
            q.put(("state", self.state()))
            q.put(("history", list(self._history)))
            self._pages.add(q)
        return q

    def leave(self, q: queue.Queue) -> None:
        with self._lock:
            self._pages.discard(q)
            if not self._pages:
                self._no_page_since = time.monotonic()

    def _send(self, event: str, data: object) -> None:
        with self._lock:
            for q in list(self._pages):
                try:
                    q.put_nowait((event, data))
                except queue.Full:              # too slow: it must connect again
                    self._pages.discard(q)
                    while not q.empty():
                        q.get_nowait()
                    q.put_nowait(("end", None))

    def _update(self, **fields) -> None:
        with self._lock:
            for name, value in fields.items():
                setattr(self, "_" + name, value)
            self._send("state", self.state())

    def _abandoned(self) -> bool:
        with self._lock:
            return not self._pages and time.monotonic() - self._no_page_since > NO_PAGE_S

    def state(self) -> dict:
        with self._lock:
            band, setup = BANDS[self._band], self._setup
            low, high = live.view_range(band)
            reference = self._reference()
            return {
                "mode": self._mode, "message": self._message, "band": self._band,
                "bands": [{"name": b.name, "who": b.who} for b in BANDS],
                "view": [low, high], "limits": [band.low_mhz, band.high_mhz],
                "receiver": None if setup is None else {
                    "name": setup.info.product or setup.info.name, "tuner": setup.tuner,
                    "gain_db": setup.gain_db, "gains_db": list(setup.gains_db)},
                "gain_db": self._cfg["sdr"]["gain_db"],
                "live": dict(self._live),
                "reference": None if reference is None else {
                    k: reference[k] for k in ("taken", "smallest_db", "level")},
                "marks": list(self._marks), "spots": list(self._spots), "watch": self._watch,
                "antenna": self._cfg["scan"]["antenna"], "folder": self.folder.name,
                "devices": list(self._devices), "load": self._load,
                "steps": [{"label": s.label, "title": s.title, "ask": s.ask, "done": self._done(s)}
                          for s in self._steps()],
                "scan": dict(self._scan) if self._scan else None}

    # -- jobs ----------------------------------------------------------------- #

    def _start(self, target: Callable, *args) -> None:
        self._halt()
        if self._closed:
            return
        self._stop = threading.Event()
        self._job = threading.Thread(target=self._guard, args=(target, self._stop, *args),
                                     daemon=True)
        self._job.start()

    def _halt(self) -> None:
        self._stop.set()
        if self._job and self._job is not threading.current_thread():
            self._job.join()
        self._job = None

    def _guard(self, target: Callable, stop: threading.Event, *args) -> None:
        message = ""
        try:
            message = target(stop, *args) or ""
        except ScanStopped as e:
            message = str(e)
        except (SdrError, scanfile.ScanFileError, OSError) as e:
            message = f"{e}"
        except Exception as e:                  # the page must hear of it, not only the terminal
            message = f"internal error: {e!r}"
            raise
        finally:
            with self._lock:
                self._history.clear()
                self._update(mode="idle", message=message, live={}, scan=None, watch=None)

    def _not_scanning(self) -> None:
        if self._mode == "scanning":
            raise Busy("a scan is running: wait for it, or stop it")

    def close(self) -> None:
        with self._command:
            self._closed = True
            self._halt()

    def stop(self) -> None:
        with self._command:
            self._halt()

    # -- live ----------------------------------------------------------------- #

    def _reference(self) -> dict | None:
        """The reference made with this receiver, gain and band, if there is one."""
        if self._setup is None:
            return None
        return self._references.get(self._key(self._setup, self._band))

    @staticmethod
    def _key(setup: Setup, band: int) -> tuple:
        return (setup.info.name, setup.info.serial, setup.tuner, setup.gain_db, band)

    def open(self, band: int, *, take: bool = False) -> None:
        """Receive one band. `take`: first a new reference, with everything off."""
        if not isinstance(band, int) or isinstance(band, bool) or not 0 <= band < len(BANDS):
            raise ValueError("no such band")
        with self._command:
            self._not_scanning()
            self._halt()
            with self._lock:
                self._history.clear()
                self._marks.clear()
                self._no_page_since = time.monotonic()
                self._update(mode="live", band=band, message="", watch=None,
                             live={"status": "starting"})
                self._send("history", [])
            self._start(self._run_live, band, take)

    def take_reference(self) -> None:
        self.open(self._band, take=True)

    def set_gain(self, gain_db: float) -> None:
        if isinstance(gain_db, bool) or not isinstance(gain_db, int | float) or not (
                -10 < gain_db <= 60):
            raise ValueError("no such gain")
        with self._command:
            self._not_scanning()
            was_live = self._mode == "live"
            self._halt()
            with self._lock:
                self._references.clear()        # they are of the old gain
                self._spots.clear()
                self._cfg["sdr"]["gain_db"] = float(gain_db)
                self._update(setup=None)
            if was_live:
                self.open(self._band)

    def _overload(self, setup: Setup, low: float, high: float) -> float | None:
        """The frequency in MHz where the receiver is overloaded, or None."""
        with sdr.Receiver(setup.index) as receiver:
            worst, at = max((receiver.clipped_fraction(mhz * 1e6, setup.gain_db), mhz)
                            for mhz in np.arange(low + 1, high, 2.0).tolist())
        return round(at, 1) if worst > self._cfg["scan"]["clip_limit"] else None

    def _run_live(self, stop: threading.Event, index: int, take: bool) -> str:
        band = BANDS[index]
        low, high = live.view_range(band)
        setup = prepare(self._cfg, say=lambda _text: None)
        if sdr.usable_ranges([(low, high)], setup.tuner, setup.info.is_blog_v4) != [(low, high)]:
            raise SdrError(f"the {setup.tuner} tuner of this receiver does not reach {band.name}")
        key = self._key(setup, index)
        if take:
            self._references.pop(key, None)
        overloaded = self._overload(setup, low, high)
        self._update(setup=setup, live={
            "status": "starting", "overloaded_mhz": overloaded,
            "checked": datetime.now().strftime("%H:%M"),
            "taking": 0 if take and overloaded is None else None})
        taken: list[np.ndarray] = []
        heard = time.monotonic()
        with Stream(self._cfg, setup, low, high) as stream:
            while not stop.is_set():
                if self._abandoned():
                    return "Stopped, because no page was open."
                second = stream.read(1.0, stop)
                if second is None:
                    if time.monotonic() - heard > SILENCE_S:
                        raise SdrError("rtl_power gives no data: unplug the receiver, plug it in "
                                       "again and repeat")
                    continue
                heard = time.monotonic()
                if second.fault:
                    self._second(lost=second.fault)
                    continue
                freq, level = live.bins(second.hops)
                taking = self._live.get("taking")
                if taking is not None:
                    taken.append(level)
                    if len(taken) < live.SECONDS:
                        self._live_status(status="running", taking=len(taken))
                    else:
                        self._keep(key, live.make_reference(freq, taken), band)
                        self._live_status(status="running", taking=None)
                elif self._live.get("status") != "running":
                    self._live_status(status="running")
                self._measured(key, band, freq, level, overloaded is not None)
        return ""

    def _live_status(self, **fields) -> None:
        with self._lock:
            self._update(live={**self._live, **fields})

    def _keep(self, key: tuple, ref: live.Reference, band) -> None:
        mhz = ref.freq / 1e6
        inside = (mhz >= band.low_mhz) & (mhz <= band.high_mhz)
        self._references[key] = {
            "ref": ref, "taken": datetime.now().strftime("%H:%M"),
            "smallest_db": round(float(np.median(ref.threshold[inside])), 1),
            "level": live.columns(ref.level)}

    def _measured(self, key, band, freq, level, overloaded: bool) -> None:
        kept = self._references.get(key)
        increase = live.above(kept["ref"], freq, level) if kept and not overloaded else None
        frame: dict = {"now": live.columns(level)}
        if increase is not None:
            frame["added"] = live.columns(increase)
            frame["peaks"] = [vars(p) for p in live.peaks(kept["ref"], increase, band)]
            if self._watch is not None:
                near = np.abs(freq - self._watch * 1e6) <= 2.5 * float(np.median(np.diff(freq)))
                if near.any() and np.isfinite(increase[near]).any():
                    frame["watch"] = round(float(np.nanmax(increase[near])), 1)
        self._second(**frame)

    def _second(self, **frame) -> None:
        with self._lock:
            self._seq += 1
            frame |= {"seq": self._seq, "t": round(time.monotonic(), 2)}
            self._history.append(frame)
            self._send("second", frame)

    def _running(self) -> None:
        if self._mode != "live":
            raise Busy("live is not running")

    def mark(self, text: str) -> None:
        """What the builder just switched, on the history."""
        text = _clean(text, "the mark")
        with self._lock:
            self._running()
            self._marks = [*self._marks, {"t": round(time.monotonic(), 2), "text": text}][-20:]
            self._update()

    def watch(self, mhz: float | None) -> None:
        if mhz is not None:
            low, high = live.view_range(BANDS[self._band])
            if isinstance(mhz, bool) or not isinstance(mhz, int | float) or not low <= mhz <= high:
                raise ValueError("that frequency is not in this band")
            self._running()
        self._update(watch=mhz)

    def spot(self, text: str) -> None:
        """Keep the value of the watched frequency at one place of a cable."""
        text = _clean(text, "the name of the spot")
        with self._lock:
            self._running()
            last = self._history[-1] if self._history else {}
            if last.get("watch") is None or time.monotonic() - last["t"] > 3:
                raise Busy("there is no value to keep now")
            self._spots = [*self._spots, {"text": text, "mhz": self._watch,
                                          "db": last["watch"]}][-50:]
            self._update()

    def clear_spots(self) -> None:
        self._update(spots=[])

    # -- the procedure -------------------------------------------------------- #

    def _steps(self) -> list[Step]:
        return steps(self._devices, self._load)

    def _done(self, step: Step) -> str | None:
        """When it was scanned, or None. During a scan this never reads a half written file."""
        path = scanfile.path_for(self.folder, step.label)
        try:
            return datetime.fromtimestamp(path.stat().st_mtime).strftime("%H:%M")
        except OSError:
            return None

    def _any_done(self) -> bool:
        return any(self.folder.glob(f"*{scanfile.SUFFIX}"))

    def add_device(self, name: str) -> None:
        name = _clean(name, "the name")
        with self._command, self._lock:
            self._not_scanning()
            if name.lower() in (d.lower() for d in [*self._devices, ALL]):
                raise ValueError(f"{name} is already in the list")
            if len(self._devices) >= 40:
                raise ValueError("the list is full")
            self._devices.append(name)
            self._update()

    def remove_device(self, name: str) -> None:
        with self._command, self._lock:
            self._not_scanning()
            step = next((s for s in self._steps() if s.device == name), None)
            if step is None or name == ALL:
                raise ValueError("no such device")
            if self._done(step):
                raise Busy(f"{name} is scanned already: its file stays in the report")
            before = {s.device: s.label for s in self._steps()}
            left = [d for d in self._devices if d != name]
            if any(before[s.device] != s.label for s in steps(left, self._load) if s.device):
                raise Busy("another device has the same name with a number after it")
            self._update(devices=left)

    def set_load(self, load: bool) -> None:
        if not isinstance(load, bool):
            raise ValueError("yes or no")
        with self._command:
            self._not_scanning()
            self._update(load=load)

    def set_antenna(self, text: str) -> None:
        text = _clean(text, "the antenna")
        with self._command, self._lock:
            self._not_scanning()
            if text != self._cfg["scan"]["antenna"] and self._any_done():
                raise Busy("scans with another antenna cannot be compared: start a new session")
            self._cfg["scan"]["antenna"] = text
            self._update()

    def scan(self, label: str, *, again: bool = False) -> None:
        with self._command:
            self._not_scanning()
            step = next((s for s in self._steps() if s.label == label), None)
            if step is None:
                raise ValueError("no such step")
            if self._done(step) and not again:
                raise Busy(f"{step.title} is scanned already")
            if not self._cfg["scan"]["antenna"].strip() and step.label != "load-1":
                raise Busy("say which antenna is on the receiver, and where it is")
            self._halt()
            self._update(mode="scanning", message="", scan={
                "label": step.label, "title": step.title, "part": 0, "parts": 0, "notes": []})
            self._start(self._run_scan, step, again)

    def _run_scan(self, stop: threading.Event, step: Step, again: bool) -> str:
        notes: list[str] = []

        def say(text: str) -> None:
            text = text.strip()
            if text.lower().startswith("warning") or text.startswith(
                    ("samples", "the ", "incomplete")):
                notes.append(text)
                self._update(scan={**self._scan, "notes": list(notes)})

        def progress(part: int, parts: int, low: float, high: float) -> None:
            self._update(scan={**self._scan, "part": part, "parts": parts, "low_mhz": low,
                               "high_mhz": high})

        run_scan(self._cfg, step.label, self.folder, device=step.device, overwrite=again, say=say,
                 stop=stop, progress=progress)
        return " ".join(n for n in notes if n.lower().startswith("warning"))

    # -- the report ----------------------------------------------------------- #

    def result(self) -> Comparison:
        """The comparison of every scan in the folder, also written there as `rbemc compare`
        does. Raises `CompareError` or `ScanFileError`."""
        with self._command:
            paths = sorted(self.folder.glob(f"*{scanfile.SUFFIX}"))
            key = [(p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in paths]
            if self._result is None or self._result[0] != key:
                made = compare(self._scans(), self._cfg["compare"]["threshold_sigmas"])
                report.write(made, self.folder)
                self._result = (key, made)
            return self._result[1]
