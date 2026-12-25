# Plan: find interference with an RTL-SDR

Date 2026-12-24. Requirement: `rb-platform` `requirements/RBP-004-emc-scan.md`.

## Make or buy

| Existing tool | What it does | Fits? |
|---|---|---|
| [RTLSDR-Scanner](https://github.com/EarToEarOak/RTLSDR-Scanner) | wide scans in a desktop window, export to CSV | A manual way to do it today. No off/on comparison, no aircraft bands |
| [EMI_mapper](https://github.com/CGrassin/EMI_mapper) | picture of the emissions of a board with a near-field probe and a camera or 3D printer | Good for the bench work on `rb-pcb`, not for an aircraft |
| `rtl_power` (part of rtl-sdr) | sweeps a range and writes power per bin to CSV | **Use it as the scanner** of the first version |
| Laboratory pre-compliance | calibrated, with antennas and a shielded room | The only way to say "within limits". Needed before any DO-160 claim |

**Decision proposed: a small own tool on top of `rtl_power`.** The scanning exists. What no tool found
does is the part a builder needs: switch devices on one by one, subtract, and say "the display
supply adds 18 dB at 121.5 MHz". Licences and maintenance state of the two GitHub tools were not
checked, because nothing of them is reused. `rtl_power` still has to be tried on the Pi.

## What the receiver can and cannot do

- Range: most R820T2 receivers start at about 24 MHz. The
  [RTL-SDR Blog V4](https://www.rtl-sdr.com/wp-content/uploads/2024/12/RTLSDR_V4_Datasheet_V_1_0.pdf)
  is listed for 500 kHz to 1.766 GHz. **"From 0 Hz" is not possible**: the report states what was
  not covered. Below 24 MHz is where switching supplies are strongest, so recommend a V4.
- The FC0012 on some aircraft stops below 1 GHz and has little gain control. Report its range,
  do not guess.
- It is not calibrated, has 8 bits, and makes its own spurs. A strong FM station can create false
  signals everywhere. So: fixed gain, never automatic; a clipping check; and one scan with the
  antenna replaced by a 50 Ω load to know the receiver's own spurs.

## Bands that matter, in order of risk

| Band, MHz | Who suffers |
|---|---|
| 1575.42 ± 10 | GPS |
| 118–137, and 121.5 | radio, emergency |
| 1090 ± 2 | traffic (1090ES) |
| 868.0–868.6 | FLARM and OGN in Europe |
| 108–118 | VOR, localizer |
| 978 ± 1 | UAT, United States |
| 329–335 | glide slope |
| 406.0–406.1 | emergency beacon |

GPS is above the 1 GHz that was asked for, but a computer or a display that jams GPS is the case
with the worst effect, and a V4 or R820T2 reaches it. Real GPS signals are far below the noise of
this scan: it finds interferers, not the health of the GPS.

## Procedure for the builder

1. Outside, away from the hangar, engine off, on battery. Note what is connected.
2. The receiver's antenna in a fixed place in the cockpit. A small near-field loop comes later, to
   find the cable.
3. The scanner runs on a laptop or a second Pi. If it runs on the RB-01 itself, the RB-01 can
   never be "off", and the services that use the receiver must be stopped first.
4. Scan A with everything off, twice. The difference between the two is the noise of the method.
5. Switch on one device, wait, scan. Repeat for each device, then all together.
6. Scan A again. If it moved, the surroundings changed: repeat.

## Report

Per device: bands with an increase above the method's own noise, the frequency, the increase in dB,
and whether it is one line (clock, display) or wide (switching supply). First table: the five
worst findings in the bands above. Then a short list of things to try: ferrite, shielded cable,
distance from the antenna, another supply. Files: CSV, one HTML page that works offline, JSON for
RB-01 later.

## Shape of the code

    rbemc scan --label off-1            one sweep to a file, with receiver, gain, bin, time
    rbemc compare off-1 off-2 display   the difference and the report
    rbemc guide                         walks through the procedure

`scan` calls `rtl_power`; `compare` is pure numpy and holds most of the tests. Detection: for each
bin, the increase over the maximum of the "off" scans; then grouping of neighbours. The
threshold comes from off-1 against off-2, not from a fixed number.

## Steps

1. Skeleton from `rb-sdr-radio`: **built**. The configuration is inside the package, so that
   `pip install` works on a laptop.
2. `compare` with synthetic scans (one line, a comb, wide noise, a station that comes and goes):
   **built**.
3. `scan` and `guide`: **built**, tested with a fake `rtl_power` and a fake `librtlsdr`. Still open
   with a real receiver: see below.
4. Bench trial with a known noisy USB supply.
5. One aircraft, with the owner. Then a page in `rb-manuals`.
6. DEB and OTA package: **built**, installed in a Debian Trixie container, not yet on a unit. They
   hold the command-line tool only, without a service.
7. A web interface that shows one band live: **built**, see [plan-web.md](plan-web.md).
8. Audio output, to listen to AM and FM: **planned**, RBP-007, see
   [plan-web.md](plan-web.md#next-listen-to-am-and-fm).
9. Maybe an RB-01 addon, once the command-line tool is trusted.

## To measure with a real receiver

- The time for a whole scan. Estimated at two to three minutes: 12 chunks of 10 s, plus the start.
- The spur list with a 50 Ω load, and the default gain of 32.8 dB (taken from `rb-sdr-radio`)
  near a strong FM station.
- That the tuner prints one "PLL not locked" at start-up and no more. This is from the source of
  rtl-sdr 2.0.2; if a receiver prints more, `scan` would refuse good chunks.
- Whether an R820T still locks at GPS L1 when hot. If not, the report says GPS was not scanned.
- `rtl_power` on the Pi, and the driver check for the V4.
- False findings with real stations. In simulation, FM stations moving by 3 dB gave one in 24
  comparisons, outside the aircraft bands.

## To decide

1. Which receiver to recommend: still open. Proposed RTL-SDR Blog V4. It needs a recent driver on the Pi.
2. Is GPS L1 included, although it is above 1 GHz? Built as proposed: yes.
