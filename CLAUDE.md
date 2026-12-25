# CLAUDE.md - rb-emc-scanner

Built, not yet run with a receiver. Read [docs/plan.md](docs/plan.md) first. Requirements:
RBP-004 and RBP-006 in `../rb-platform`; follow its `AGENTS.md`.

    .venv/bin/ruff check . && .venv/bin/pytest
    ../rb-platform/tools/check_requirements.py --repo .

- Python 3.11 or later, numpy. Take the RTL-SDR handling and the config, test and packaging
  layout from `../rb-sdr-radio`; keep the AGPL-3.0 header on every source file.
- Receive only. Never transmit.
- Levels are relative (dB above the "all off" scan). Never print dBµV/m, "pass" or "compliant".
- Tests run without a receiver, on synthetic scans.
- The repository is public: no registrations, no positions, no copied standards.
- `compare.py` stays pure: no files, no receiver. `scan.py` explains what `rtl_power` hides.
- `live.py` is pure too. `session.py` is the only owner of the receiver, `web.py` the only network code.
- `rbemc/web/`: no framework, nothing loaded from elsewhere, names only as text (`textContent`).
- A measurement that failed is absent from the file and stated in the report, never a number.
- DEB and OTA package: `../rb-platform/docs/packaging.md`. The component name `rbemcscanner` never
  changes. Dependencies must exist in Debian Trixie: `packaging/check_install.sh dist` proves it.
