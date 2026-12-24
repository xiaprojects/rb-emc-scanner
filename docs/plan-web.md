# Plan: see the interference live in a browser

Date 2026-12-24. State: **planned**, no code. It extends [plan.md](plan.md), which stays valid.

Today the builder scans for minutes and reads a report afterwards. The need: switch a charger on and
see the noise appear, then move along the cables and see where it is strongest.

![Live screen, simulated](web/live.png)

All pictures here are drawings with simulated data.

## What the builder gets

`rbemc web` starts a page on the laptop that holds the receiver, and opens the browser.

| Screen | What it is for |
|---|---|
| **Live** | One band, once a second: the level now, the quiet reference, and the last 60 seconds. A tap on "USB charger" marks the moment it was switched |
| **Find the cable** | One frequency as one large number, on a phone, while the other hand moves a small loop |
| **Measure** | The procedure of `rbemc guide`, with buttons. It writes the same scan files |
| **Report** | Bands against devices in one table, and the files of today to save |

[Measure](web/measure.png) · [Report](web/report.png) · [Find the cable](web/find-the-cable.png) ·
[When something is wrong](web/faults.png)

## Three limits that shape it

1. **Live shows one band, not everything.** A whole scan takes an estimated two to three minutes. One
   aircraft band is at most 20 MHz wide, and `rtl_power` can repeat it every second. The page
   says that the other bands are not being received.
2. **Live is for searching, Measure is for the answer.** One look is not two "off" scans and a threshold.
   Live makes no findings, writes nothing in a report, and its reference is never compared with
   saved scans: the tuning steps differ.
3. **The screen makes noise too.** The laptop was on during the reference, so it cancels only while it stays
   the same. A phone does not cancel when it moves: flight mode with Wi-Fi on, away from the loop.

## How it works

    browser  <-- events, once a second --  web.py  <--  session.py  <--  live.py  <--  rtl_power
             --  commands (POST)       -->                          <--  scan.py, compare.py

- **`live.py`**: runs `rtl_power` without `-1`, with `-i 1`, on one band. Read in the source of 2.0.2:
  it writes and flushes a complete set of rows at each interval, and one second is its minimum. The fault
  checks of `scan.py` apply to each second: "dropped samples" or a tuner without lock empties that part.
- **`session.py`**: the only owner of the receiver, in one of three states: idle, live, scanning. A scan
  stops live first. Without an open page for 30 seconds, live stops and frees the receiver.
- **`procedure.py`**: the steps of `guide.py` as a list, so that terminal and browser cannot differ.
- **`web.py`**: Python's own `http.server`, as in `rb-llm`, and Server-Sent Events. No new
  dependency. Page, script and style are files in the package: no internet, no CDN, no build step.
- **`compare.py`** does not change and stays pure.

| Alternative | Why not |
|---|---|
| Read the receiver ourselves with `sdr.py` | Faster than once a second, but a second measurement path to verify. Later, if one second is too slow |
| WebSocket, Flask or FastAPI | A dependency, for data that flows one way |
| A page inside RB-01 | The RB-01 must be off for the "off" scans, and is itself a suspect |
| OpenWebRX, SDR++ and similar | Good live receivers, without a quiet reference, bands or devices |

## Never show an old number

| Condition | The page shows |
|---|---|
| No data for 3 seconds, or the receiver is gone | an empty graph, "No data since", no number |
| No quiet reference | the level, without an increase |
| Overload | a grey graph, no list of lines, "lower the gain" |
| Lost samples | a hole, never filled with older values |
| Another gain, antenna or receiver | the reference is discarded |
| The page lost the program | the same as no data |

Overload needs care: `rtl_power` does not report it, and `scan.py` measures it afterwards with the
receiver free. Proposed: check when a band is opened and when a reference is taken, and show the time of
the last check.

## Security

- It listens on `127.0.0.1` only. `rbemc web --lan` opens it to the phone, prints an address with a random
  code for this session, and refuses everything without it.
- It checks the `Host` and `Origin` headers, so that another web page cannot command the scanner.
- Labels go through the check that `scan` has today, so no request can name a file outside the session.
- Nothing starts at boot, and the packages still hold no service. It only receives.

## Requirement (draft, to be entered in rb-platform)

A new function needs its own requirement: adding these to RBP-004 would undo its state "built". The number is
given in `rb-platform`.

| | It shall | Verified by |
|---|---|---|
| 10 | show the level of one selected aircraft band at least every 2 seconds, with the quiet reference | test with a fake `rtl_power`; the rate on hardware: bench |
| 20 | show an increase only against a reference with the same receiver, gain, antenna and band | test |
| 30 | remove the values within 3 seconds when data stops, and show lost or overloaded data as not available | test |
| 40 | lead through the procedure of `rbemc guide` and write the same files and the same report | test: both give identical results |
| 50 | state that levels are relative and which bands are not being received, never "pass" or a field strength | test on the texts |
| 60 | work without internet, listen only on the local computer unless told otherwise, and then ask for a code | test |
| 70 | free the receiver when it ends, fails, or no page is open for 30 seconds | test |

| Impact | Answer |
|---|---|
| Safety | Ground use only. A quiet graph can be read as "no interference": the text under it says what it is not |
| Pilot | None in flight |
| Shared data | None. Scan and report formats do not change |
| Privacy and security | New: a local web page that can start a scan. See Security |
| Manuals | [builder-guide.md](builder-guide.md), later the page in `rb-manuals` |
| Certification records | None |

## Steps

Each step is a pull request of its own and is useful without the next.

1. **Trial with a real receiver, before any code**: does `rtl_power -i 1` really deliver every second for
   the 20 MHz of GPS, for ten minutes, on a laptop and on a Pi? If not, the design changes here.
2. `live.py` and `session.py`, tested with the fake `rtl_power`, with every condition of the table above.
3. `web.py` and the Live screen. **From here the builder sees the interference live.**
4. `procedure.py`, then Measure and Report.
5. Find the cable, with `--lan` and the code.
6. Packages, tutorial, bench trial with a known noisy USB supply.

## To decide

1. Is the laptop with an optional phone right? Proposed: yes, and no page inside RB-01 for now.
2. Is once a second enough? Proposed: yes, for the first version.
3. Is the phone view in the first release? Proposed: after Live and Measure, because it needs `--lan`.
4. Which loop to recommend for finding the cable? Open: none was tried.
