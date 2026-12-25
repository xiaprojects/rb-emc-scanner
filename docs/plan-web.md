# Plan: see the interference live in a browser

Date 2026-12-25. Requirement: RBP-006. State: **built**, tested with a fake receiver and in a browser. It has
never run with a real receiver. It extends [plan.md](plan.md), which stays valid.

Today the builder scans for minutes and reads a report afterwards. The need: switch a charger on and
see the noise appear, then move along the cables and see where it is strongest.

![Live screen, simulated](web/live.png)

All pictures here are the drawings made before the code, with simulated data. The program looks almost the
same.

## What the builder gets

The shell commands stay as they are. `rbemc web` serves the same functions as a page on the local IP
network, from the computer that holds the receiver, and prints the addresses to open.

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

    browser  <-- events, once a second --  web.py  <--  session.py  <--  stream.py, live.py  <--  rtl_power
             --  commands (POST)       -->                          <--  scan.py, compare.py, procedure.py

- **`stream.py`**: runs `rtl_power` without `-1`, with `-i 1`, on one band. Read in the source of 2.0.2:
  it writes and flushes a complete set of rows at each interval, and one second is its minimum. The fault
  checks of `scan.py` apply to each second. The message does not say which part of the band was hit, so
  the whole second is dropped.
- **`live.py`**, pure numpy: a reference of 10 seconds, its own noise as the threshold, and never less than
  2 dB, because the level of a receiver drifts.
- **`session.py`**: the only owner of the receiver, in one of three states: idle, live, scanning. A scan
  stops live first, and nothing but the builder stops a scan. Without an open page for 30 seconds, live stops and frees the receiver.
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
| Lost samples | nothing for that second, and an empty line in the history |
| Another gain, antenna or receiver | the reference is discarded |
| The page lost the program | the same as no data |

Overload needs care: `rtl_power` does not report it, and it can be measured only while the receiver is free. So
it is checked when a band is opened and when a reference is taken, not during live.

## Security

- It listens on every network of the computer, as decided. `--host 127.0.0.1` limits it to this computer.
- Other computers need a code of six digits, new at each start and part of the printed address. After 20
  wrong ones, only this computer gets in. The connection is not encrypted.
- It checks the `Host` and `Origin` headers, so that another web page cannot command the scanner.
- The page loads nothing from elsewhere, and names typed by people are shown as text, never as HTML.
- Labels go through the check that `scan` has today, so no request can name a file outside the session.
- Nothing starts at boot, and the packages still hold no service. It only receives.

## Steps

Each step is a pull request of its own and is useful without the next.

1. Live, Measure, Report and Find the cable, in the packages: **built**.
2. **Trial with a real receiver: open, and first.** See below.
3. Bench trial with a known noisy USB supply, then one aircraft.
4. Listen to AM and FM: planned, after the trial.

## To measure with a real receiver

- Whether `rtl_power -i 1` delivers every second for the 20 MHz of GPS, for ten minutes, on a laptop and on
  a Pi.
- Whether 2 dB and 10 seconds are right: no false peaks in ten minutes with nothing switched, and how
  long a reference stays valid while the receiver warms up.
- Whether bands of 3 MHz are received correctly: `rtl_power` uses another sample rate for them.
- Which loop to recommend for finding the cable.

## Next: listen to AM and FM

Requirement: RBP-007, a draft in `rb-platform`. State: **planned**, no code.

The live page looks like an SDR receiver, and the next question at a line is "what is it?". An ear tells a
station from the buzz of a supply in a second.

- **What exists**: AM and FM demodulators and the receiver code in `rb-sdr-radio`. Reuse them.
- **What changes**: `rtl_power` gives levels, not samples. Sound needs our own stream of samples, about
  2.4 MHz wide. One receiver cannot watch the 20 MHz of GPS and play at the same time.
- **Proposed**: a "Listen" button at a frequency. While it plays, the graph shows only the 2.4 MHz around it,
  from the same samples, and says so. Sound goes to the browser, also on the phone. Silent at start, never
  recorded.
- **To decide**: copy the demodulators or share a package, and whether broadcast FM is needed or only
  narrow FM.
- Some countries restrict listening to certain transmissions. The page has to say so.
