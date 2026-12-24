# rb-emc-scanner

Finds the radio interference that an aircraft's own avionics make, using the RTL-SDR receiver
many builders already have. It scans with everything off, then with one device on at a time, and
says what each device added: "display adds 18 dB at 121.5 MHz".

**Status: built, 2026-12-24.** Code and automated tests exist. It has not yet run with a real
receiver, on a bench or on an aircraft.

It is not a certification test. Levels are relative, and an empty report does not show that there
is no interference. It only receives, works offline, and is for use on the ground.

## Install

On a Raspberry Pi or a computer with Debian 13 (Trixie), with the DEB of a release or of a
[build](https://github.com/xiaprojects/rb-emc-scanner/actions):

```bash
sudo apt install ./rb-emc-scanner-*-all.deb
```

It can be installed on an RB-01, which updates it from its update page, but scan with a laptop or a
second Pi: the RB-01 is never "off" for a scanner that runs on it, and the services that use the
receiver would have to be stopped first.

Or from the source, on any Linux with Python 3.11 or later:

```bash
sudo apt install rtl-sdr python3-venv
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/rbemc devices
```

An RTL-SDR Blog V4 also needs the driver of its vendor: with the stock one it receives nothing
usable, and `rbemc` refuses it. It is the only one that scans below 24 MHz.

## Use

New to this? Start with the [tutorial for builders](docs/builder-guide.md): what to look for, how to find
the part that radiates, and how to confirm a cure. [frequencies.md](docs/frequencies.md) lists the
frequencies that matter to each device.

```bash
rbemc guide        # the whole procedure, step by step
```

Or by hand, with the antenna in one fixed place:

```bash
rbemc scan --label off-1 --antenna "short whip, on the glareshield"    # everything off
rbemc scan --label off-2 --antenna "short whip, on the glareshield"
rbemc scan --label display --antenna "short whip, on the glareshield"  # only the display on
rbemc scan --label off-3 --antenna "short whip, on the glareshield"    # everything off again
rbemc compare                                       # report.html, report.csv, report.json
```

- `load-1` is a scan with a 50 Ω load instead of the antenna. It shows the receiver's own false
  signals (`rbemc spurs load-1`), and the report then marks them.
- `display-2` is a second scan of `display`. Only what is in both counts, which removes stations
  that were on the air by chance. Do this to confirm a finding.
- If a scan says the receiver is overloaded, repeat **all** the scans with a lower `--gain`.
- Scans with a different gain, receiver, antenna or setting are not compared.
- Scans and reports stay on your computer. Scan files hold the serial number of the receiver.

Settings: [rbemc/data/config.json](rbemc/data/config.json). Put only what you change in
`~/.config/rbemc/config.json`, for example `{"scan": {"antenna": "short whip"}}`.

## Development

Requirement: `RBP-004` in [rb-platform](https://github.com/xiaprojects/rb-platform). Design:
[docs/plan.md](docs/plan.md). No receiver is needed:

```bash
.venv/bin/pip install -r requirements.txt
.venv/bin/ruff check .
.venv/bin/pytest
```

Packages, built by GitHub Actions on every push to any branch (rules:
[packaging.md](https://github.com/xiaprojects/rb-platform/blob/main/docs/packaging.md)):

```bash
packaging/build_deb.sh dist               # rb-emc-scanner-<release>-all.deb
ota/build_ota.sh dist/*.deb dist          # rbemcscanner-<number>-<date>.tgz, from the DEB
packaging/check_install.sh dist           # install, update and remove in a Debian container
```

A release raises `__version__` in `rbemc/__init__.py`, `version` in `pyproject.toml`, and the whole
number in `ota/rbemcscanner.version`, in one commit, tagged `v<release>`.

Licence: AGPL-3.0 ([LICENSE](LICENSE)).
