# rb-emc-scanner: finds interference from your own avionics

Python 3.11 with numpy, on an RTL-SDR dongle. For the ground only. Requirements: RBP-004, RBP-006, RBP-007. Guides: `CLAUDE.md`,
`docs/plan.md`, `docs/plan-web.md`.

This repository owns this page: update it in the same pull request as the change that makes it wrong. The steps and rules
common to all projects are in the [RB-Avionics tutorial](https://github.com/xiaprojects/rb-platform/blob/main/docs/tutorial/README.md).

## Development box

**Needs:** Python 3.11 or later. `librtlsdr-dev` for one group of tests, Docker for the installation test. No receiver.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/ruff check .
.venv/bin/pytest
../rb-platform/tools/check_requirements.py --repo .
```

**Packages:**

```bash
packaging/build_deb.sh dist
ota/build_ota.sh dist/*.deb dist
packaging/check_install.sh dist       # installs, updates and removes in a Debian container
```

## Bench

This is what the project misses most: it has never run with a real receiver.

**Needs:** a laptop or a second Raspberry Pi, not the RB-01 under test; a dongle; a short antenna; a USB supply you know to be
noisy; a 50 Ω load if you have one.

1. Install the DEB of the `packages-<commit>` artifact. `rbemc devices` names the receiver.
2. Fix the antenna and do not move it again. `rbemc guide` leads through the scans: all off twice, the noisy supply on, all off
   again.
3. The report names the supply and the band. A comparison between two "all off" scans is empty.
4. Repeat one scan with another `--gain`: the comparison is refused.
5. `rbemc web`: open the GPS band on a phone for ten minutes. No gap; switch the supply on and see it appear.
6. Pull the dongle during a scan and during the live page. The values go away within 3 seconds, the program says why, and
   `rtl_test -t` can use the dongle afterwards.
7. Then an aircraft on the ground, engine off, with its owner. External power if possible.

Report the receiver model, the antenna, the gain and the findings. Scan files hold the serial number of the receiver:
do not attach them without removing it.

## Flight

None. It is for use on the ground. A cure found with it is confirmed in flight with the function that suffered: GPS, radio
or VOR.

## Watch out

- Levels are relative. Never write "pass", "compliant" or a field strength.
- `compare.py` and `live.py` stay free of files, network and receiver.
- The component name `rbemcscanner` never changes.
