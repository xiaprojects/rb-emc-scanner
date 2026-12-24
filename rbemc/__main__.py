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

"""rb-emc-scanner: what each avionics device adds to the radio noise. It only receives.

    rbemc web                            the same in a browser, with a live view of one band
    rbemc guide                          the whole procedure, step by step
    rbemc devices                        list the receivers
    rbemc scan --label off-1             one sweep with everything off
    rbemc scan --label load-1            one sweep with a 50 ohm load instead of the antenna
    rbemc scan --label display           one sweep with only the display on
    rbemc compare off-1 off-2 display    the difference, and the report
    rbemc spurs load-1                   the receiver's own false signals

Labels off-N and load-N have that meaning. Any other label is a device, and display-2 is the
second scan of "display".
"""

from __future__ import annotations

import argparse
import signal
import sys
from datetime import datetime
from pathlib import Path

from rbemc import __version__, report, scanfile
from rbemc.compare import CompareError, compare, receiver_spurs
from rbemc.config import ConfigError, load
from rbemc.scan import run_scan
from rbemc.sdr import Receiver, SdrError, list_devices


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", type=Path, help="configuration file, laid over the defaults")
    receiver = argparse.ArgumentParser(add_help=False)
    receiver.add_argument("--antenna", help="which antenna, and where it is")
    receiver.add_argument("--gain", type=float, metavar="DB", help="fixed tuner gain")
    receiver.add_argument("--serial", help="serial number of the receiver to use")

    ap = argparse.ArgumentParser(prog="rbemc", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"rb-emc-scanner {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("devices", help="list the RTL-SDR receivers")
    p = sub.add_parser("guide", help="the whole procedure, step by step",
                       parents=[common, receiver])
    p.add_argument("--dir", type=Path, help="new folder for the scans and the report")
    p = sub.add_parser("web", help="a page on the local network: live view, scans, report",
                       parents=[common, receiver])
    p.add_argument("--dir", type=Path, help="folder of the scans: a new one, or one to go on with")
    p.add_argument("--host", default="0.0.0.0", metavar="IP",
                   help="address to listen on (default: all; 127.0.0.1: only this computer)")
    p.add_argument("--port", type=int, default=8092, choices=range(65536), metavar="N",
                   help="default 8092")
    p = sub.add_parser("scan", help="one sweep to a file", parents=[common, receiver])
    p.add_argument("--label", required=True, help="off-1, load-1, or the device that is on")
    p.add_argument("--device", help="name of the device for the report (default: the label)")
    p.add_argument("--dir", type=Path, default=Path("."), help="folder of the scans")
    p.add_argument("--force", action="store_true", help="replace a scan with the same label")
    p = sub.add_parser("compare", help="what each device added", parents=[common])
    p.add_argument("scans", nargs="*", help="labels or files (default: every scan in --dir)")
    p.add_argument("--dir", type=Path, default=Path("."), help="folder of the scans")
    p.add_argument("--out", type=Path, help="folder of the report (default: --dir)")
    p = sub.add_parser("spurs", help="the receiver's own false signals", parents=[common])
    p.add_argument("scan", help="label or file of a scan with a 50 ohm load")
    p.add_argument("--dir", type=Path, default=Path("."), help="folder of the scans")
    return ap


def _with_options(cfg: dict, args) -> dict:
    if args.antenna is not None:
        cfg["scan"]["antenna"] = args.antenna
    if args.gain is not None:
        cfg["sdr"]["gain_db"] = args.gain
    if args.serial is not None:
        cfg["sdr"]["device_serial"] = args.serial
    from rbemc.config import validate
    validate(cfg)
    return cfg


def _path(folder: Path, name: str) -> Path:
    return Path(name) if name.endswith(scanfile.SUFFIX) else scanfile.path_for(folder, name)


def _devices() -> int:
    found = list_devices()
    if not found:
        print("no RTL-SDR receiver found")
        return 1
    for d in found:
        try:
            with Receiver(d.index) as receiver:
                tuner = receiver.tuner
        except SdrError:
            tuner = "in use"
        print(f"{d.index}  serial {d.serial or '<none>'}  {tuner}  {d.name} "
              f"({d.manufacturer} {d.product})")
    return 0


def _compare(cfg: dict, paths: list[Path], out: Path) -> int:
    result = compare([scanfile.load(p) for p in paths], cfg["compare"]["threshold_sigmas"])
    print("\n" + report.as_text(result))
    for path in report.write(result, out):
        print(f"written: {path}")
    return 0


def _spurs(cfg: dict, path: Path) -> int:
    scan = scanfile.load(path)
    if scan.kind != "load":
        raise CompareError(f"{scan.label} was not made with a 50 ohm load (label load-1)")
    spurs = receiver_spurs(scan, cfg["compare"]["threshold_sigmas"])
    print(f"{len(spurs)} line(s) made by the receiver itself")
    for mhz, db in spurs:
        print(f"  {mhz:9.3f} MHz  +{db:.1f} dB")
    return 0


def _new_folder() -> Path:
    return Path(f"rbemc-{datetime.now():%Y%m%d-%H%M}")


def _run(args) -> int:
    if args.command == "devices":
        return _devices()
    cfg = load(args.config)
    if args.command == "scan":
        run_scan(_with_options(cfg, args), args.label, args.dir, device=args.device,
                 overwrite=args.force)
        return 0
    if args.command == "compare":
        paths = ([_path(args.dir, s) for s in args.scans]
                 or sorted(args.dir.glob(f"*{scanfile.SUFFIX}")))
        return _compare(cfg, paths, args.out or args.dir)
    if args.command == "spurs":
        return _spurs(cfg, _path(args.dir, args.scan))

    cfg = _with_options(cfg, args)
    if args.command == "web":
        from rbemc.session import Session
        from rbemc.web import serve
        return serve(Session(cfg, args.dir or _new_folder()), args.host, args.port)

    from rbemc.guide import run_guide
    if not cfg["scan"]["antenna"].strip():
        cfg["scan"]["antenna"] = input("Which antenna is on the receiver, and where is it? ")
    folder = args.dir or _new_folder()
    return run_guide(lambda label, device=None: run_scan(cfg, label, folder, device=device),
                     lambda paths: _compare(cfg, paths, folder))


def _on_sigterm(_signum, _frame) -> None:
    raise SystemExit(143)           # so that the receiver is freed on the way out


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    signal.signal(signal.SIGTERM, _on_sigterm)
    try:
        return _run(args)
    except ConfigError as e:
        print(f"configuration error: {e}", file=sys.stderr)
        return 2
    except SdrError as e:
        print(f"receiver: {e}", file=sys.stderr)
        return 3
    except (CompareError, scanfile.ScanFileError) as e:
        print(e, file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nstopped", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
