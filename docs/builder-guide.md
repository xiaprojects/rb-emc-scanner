# Find what disturbs your avionics: a tutorial for builders

Your GPS loses satellites, the radio hisses, or traffic appears late. Often the cause is on board:
a USB charger, a display, an LED light. This tutorial finds which device it is, and shows how to
confirm a cure. You need a Linux laptop, an RTL-SDR receiver with a small antenna, and about two
hours outside.

Which frequency matters to which device is in [frequencies.md](frequencies.md).

> **Status, 2026-12-24.** The program has automated tests, and has not yet been used with a real
> receiver or on an aircraft. The example below is simulated. If you try it, tell us in an
> [issue](https://github.com/xiaprojects/rb-emc-scanner/issues) what happened, without your
> registration.

## What it can and cannot tell you

| It can show | It cannot show |
|---|---|
| Which device adds noise, and at which frequency | That the aircraft is free of interference, or meets a standard |
| Whether it falls in a band that your receivers use | How far your range drops: your own antennas are elsewhere |
| Whether a ferrite or a new cable made a difference | Anything below 24 MHz (0.5 MHz with an RTL-SDR Blog V4), or Wi-Fi and Bluetooth at 2.4 GHz |
| | Ignition and alternator noise: the engine is off |
| | A radio that upsets a device: see [the other direction](#the-other-direction-a-radio-that-upsets-a-device) |

The scanner finds suspects. The disturbed receiver itself has the last word, so the tutorial ends with
a check on that receiver.

## Which problem do you have?

| What you notice | Look first in the report at | Usual suspects |
|---|---|---|
| Few satellites, slow or lost GPS fix | GPS L1 | USB 3 devices and cables, chargers, a computer or display near the antenna |
| Hiss, or a squelch that opens by itself | Radio | chargers, LED lights and strobes, display cables |
| One channel is bad and the next is fine | Radio, a single line | a clock in a display or computer |
| VOR or localizer needle moves, flag shows | VOR and localizer | chargers, LED lights |
| Traffic seen late or only when close | 1090 MHz, 978 MHz, 868 MHz | a computer or supply beside the antenna |
| Noise only with the engine running | nothing: the scan cannot see it | ignition, alternator |
| Noise in the headset that the squelch does not stop | usually nothing: it comes through the wires | grounding of the audio, supply of the intercom |

Before you scan, rule out the simple causes: a loose antenna connector, a damaged coaxial cable, a GPS
antenna under metal or carbon.

## Look at it live

`rbemc web` shows one band in a browser, once a second. It is the quickest way to get a first idea, and to
try a cure. Everything in [Prepare](#1-prepare) applies here too.

1. Start `rbemc web` and open the address that it prints. On a phone in the same network, use the
   address with the code.
2. Choose the band of your problem, with everything off. Tap **Everything is off: take the reference** and
   touch nothing for 10 seconds.
3. Switch one device on, and tap its name to mark the moment. What it adds appears in a second or two.
4. To find the part that radiates, use a small loop as the antenna, take a new reference, and tap **Find the
   cable**.

Take a new reference when the antenna moves, or after some minutes. A line can also be a station on the
air: switch the device off, and see whether the line goes. Live only searches: the scans below say what each
device adds, and give the report. They can be made in the browser too, under **Measure**.

## 1. Prepare

1. Install the program ([README](../README.md#install)) and try `rbemc devices` at home.
2. Make a list of everything that can be switched on alone. Include chargers with nothing plugged in,
   LED lights, strobes, the transponder and tablets.
3. Take the aircraft outside, away from the hangar. Engine off, on battery. Mind the battery: a
   session is long, and a weak one changes the results. Do not use a mains charger meanwhile: it is
   a source of noise itself.
4. Fix the receiver's antenna in the cockpit, for example on the glareshield. From now on neither the
   antenna nor its cable moves.
5. Run the laptop on its own battery, with its charger unplugged. Phones off or far away.
6. Plug the receiver in and wait ten minutes for it to warm up.

**Nobody transmits on the aircraft while the scanner's receiver is connected.** A transmitter that
close can damage it.

## 2. Scan

```bash
rbemc guide
```

It asks for the devices, tells you what to switch, scans and writes the report. The order is:

1. If you have a 50 Ω load: one scan with it in place of the antenna. It shows false signals that the
   receiver makes by itself.
2. Everything off, twice. The difference between the two is the noise of the method.
3. One device on at a time, then all together.
4. Everything off again. If this differs from the first two, the surroundings changed.

Each scan is expected to take two to three minutes. Wait until a device has fully started before you
scan it. Give a display a normal picture and full brightness, and let a charger charge something: an
idle device can be quiet.

## 3. Read the report

Open `report.html`. This example is simulated, with three devices:

```text
Worst in the aircraft bands
  1. round display adds 7.1 dB at 1580.002 MHz (GPS L1)
  2. USB charger adds 3.2 dB at 1578.255 MHz, wide from 1565.430 to 1585.416 MHz (GPS L1)
  3. USB charger adds 5.7 dB at 136.335 MHz, wide from 118.010 to 136.997 MHz (Radio); covers 121.5 MHz emergency
  4. round display adds 20.1 dB at 119.995 MHz (Radio); one of a series about every 20000 kHz
  5. USB charger adds 5.6 dB at 114.060 MHz, wide from 112.010 to 117.999 MHz (VOR and localizer)
```

Read it in this order:

1. **Warnings.** If the receiver was overloaded, stop: lower `--gain` and repeat all the scans. If the
   surroundings changed, repeat before you believe a finding.
2. **Not scanned.** Nothing is known about these ranges.
3. **The shape of each finding.** It says more about the cause than the level does:

| Shape | What it usually is | In the example |
|---|---|---|
| wide | a switching supply. It harms every channel in the range | the USB charger, on the whole radio band |
| line | one clock. It harms the channels next to it | the display at 120 MHz |
| one of a series | multiples of one clock. The spacing **is** the clock | every 20 MHz, so a 20 MHz clock |

4. **The level.** More dB is worse at the same frequency, but no number here means "good" or "bad". 7 dB
   near GPS can matter more than 20 dB on a radio channel you never use.

**The tablet is not in the list.** That means only that it added less than the smallest increase the
report could show, about 2 dB here, in the ranges that were scanned.

To find the clock behind a line, divide: 1580 / 20 = 79, a whole number, so finding 1 comes from the
same 20 MHz clock as finding 4. One cure may solve both. [frequencies.md](frequencies.md#clocks) lists
common clocks.

## 4. Confirm the suspect

Scan the same device again with a number after its label. The report then keeps only what was in both
scans, so a station that was on the air by chance disappears. Use the folder that the guide made and the
same antenna, with only the charger on:

```bash
rbemc scan --dir rbemc-20261224-1000 --label usb-charger-2 --device "USB charger" --antenna "short whip, on the glareshield"
rbemc compare --dir rbemc-20261224-1000
```

The name after `--device` must be the one you gave to the guide, because scans with the same name are
taken together.

## 5. Find the part that radiates

A box seldom radiates by itself: its cables are the antenna. Divide the problem. Scan each time with one
thing different, and give each case its own label and name:

| Scan | If the finding goes away |
|---|---|
| Display on, video cable unplugged at the source | the video cable carries it |
| Display on from a separate USB battery | the aircraft supply or its wires carry it |
| Charger on, nothing plugged in | the load or its cable carries it |
| Device on, 1 m further from the antenna | distance alone may be the cure |

```bash
rbemc scan --dir rbemc-20261224-1000 --label display-no-video --antenna "short whip, on the glareshield"
```

Take a new "off" scan at the end (`off-4`), so that the report can tell a change in the surroundings
from a change in the device.

## 6. Cure it, one change at a time

Start with what is free:

1. **Move it.** Put the device and its cables away from the antenna that suffers, and never tie them to
   its coaxial cable.
2. **Shorten and tidy the cables.** A coil of spare cable is an antenna.
3. **Replace the supply.** For wide noise, another charger is often quicker than a filter. Choose one
   made for aircraft use, and measure it as well.
4. **Clip-on ferrite** on the cable that carries the noise, close to the device that makes it. The
   material must suit the frequency: most clip-on ferrites work best from about 30 to 300 MHz, and do
   little at GPS.
5. **Shielded cable**, with the shield connected at the connector. For GPS, distance and shielding work
   better than ferrites.
6. **Clock lines:** a slightly different pixel clock or display mode can move a line out of a band.
   This is a change to the device, so ask its maker.

After each change, scan once more and compare. Keep the change only if the finding got smaller. A cure
for one band can make another worse, so read the whole report.

Any change to aircraft wiring needs the same care, record and inspection as other work on the aircraft.
Do not remove a ground or a fuse to silence a noise.

## 7. Check the receiver that suffered

Remove the scanner. With the real installation, compare the suspect off and on:

| Receiver | What to compare |
|---|---|
| GPS | Satellites used and time to first fix, under open sky. On an RB-01 with a u-blox receiver, the jamming indicator and signal strengths in the installation manual RB-01-C, chapter 5.9.1 |
| Radio | Listen to a weak ATIS, and to an empty channel with the squelch open |
| VOR, localizer | The needle and flag on a weak station |
| 1090, 978, 868 MHz | Messages in a minute with the same traffic around. On an RB-01: `ES_messages_last_minute` and `UAT_messages_last_minute` in `/getStatus` |

If the scan shows a finding and the receiver does not suffer, note it and leave it. If the receiver
suffers and the scan shows nothing, believe the receiver.

Then check with the engine running, on the ground with a second person, for what the scan cannot see:
ignition, alternator, pumps. Do not fly to test a GPS or a radio that you depend on.

## The other direction: a radio that upsets a device

A transmitter is by far the strongest signal on board. It can enter a device through its cables, and the
scanner **cannot test this**, because it only receives. Signs that follow the push-to-talk button:

- the display flickers, or touches happen by themselves;
- engine temperatures or pressures jump: their long sensor wires are good antennas;
- a computer or a USB device restarts;
- the GPS loses its fix only during calls. Multiples of some radio channels fall on GPS:
  [see which](frequencies.md#your-own-radio-and-gps).

Test it on the ground, **with the scanner's receiver unplugged**: watch the instruments during normal
short calls on several channels. Only a person allowed to use the radio does this, only on channels where
the call is permitted, and never on 121.5 MHz. RB-01-C, chapter 12.2, has the check for an RB-01
installation.

The cures are the same: distance from the radio's antenna and coaxial cable, a sound antenna ground and
connectors, and ferrites or shielding on the sensor wires.

## What to write down

Keep with the aircraft's records: the date, what was connected, the antenna and its position, the
reports, the change you made and the scan after it. You will want it when a device is added later. Scan
files and reports stay on your computer. Remove personal details before you publish one: a scan file holds
the serial number of the receiver.
