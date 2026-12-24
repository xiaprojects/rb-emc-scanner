# CLAUDE.md - rb-emc-scanner

Plan only, no code. Read [docs/plan.md](docs/plan.md) before writing any.

- Python 3.11 or later, numpy. Take the RTL-SDR handling and the config, test and packaging
  layout from `../rb-sdr-radio`; keep the AGPL-3.0 header on every source file.
- Receive only. Never transmit.
- Levels are relative (dB above the "all off" scan). Never print dBµV/m, "pass" or "compliant".
- Tests run without a receiver, on synthetic scans.
- The repository is public: no registrations, no positions, no copied standards.
