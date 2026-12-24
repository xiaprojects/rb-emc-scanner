# Which frequencies matter, and to which device

A reference for the [tutorial](builder-guide.md). The bands are the ones the report uses, most serious
first ([rbemc/bands.py](../rbemc/bands.py)). The order is this project's judgement, not a standard.

## Bands your receivers use

| Band, MHz | What uses it | What interference does |
|---|---|---|
| 1565.42 - 1585.42 (GPS L1) | GPS position, speed, track and time. Synthetic vision, terrain, traffic distance and the navigation of a tablet depend on it | Weaker satellites, slow start, then no position. The signal is weaker than the receiver's own noise, so a small source close by is enough |
| 118 - 137 (Radio) | Voice radio, ATIS, `rb-sdr-radio`. 121.5 is the emergency channel | Hiss, an open squelch, weak stations lost. A line harms only the channels beside it |
| 1088 - 1092 | Traffic by 1090ES | Traffic seen late or only when close. Nothing tells you that it is missing |
| 868.0 - 868.6 | FLARM, OGN and ADS-L in Europe | As above |
| 108 - 118 | VOR and localizer, `rb-vor` | Unsteady needle, flag, wrong or no identification |
| 977 - 979 | UAT traffic and weather, United States | As for 1090 |
| 329 - 335 | Glide slope | Unsteady needle, flag |
| 406.0 - 406.1 | Emergency beacon | The beacon transmits here and satellites listen: noise on board matters little to it. A strong line still shows a noisy device |

Missing traffic and a squelch set high to hide noise are the dangerous ones, because the pilot sees
nothing wrong.

## Not in a band of the report

| Frequency | What uses it | Does the scan see it? |
|---|---|---|
| 0.19 - 1.75 MHz | ADF | Only from 0.5 MHz, and only with an RTL-SDR Blog V4 |
| 75 MHz | Marker beacon | Yes, listed as "outside" the bands |
| 869.525 MHz | ADS-L second channel, PilotAware | Yes, as "outside" |
| 902 - 928 MHz | FLARM in some countries outside Europe | Yes, as "outside" |
| 960 - 1215 MHz | DME; the transponder is questioned at 1030 | Only up to 1000 and around 1090 |
| 1602 MHz and around | GLONASS | No. Galileo uses the same frequency as GPS L1 |
| 2400 - 2500 MHz | Wi-Fi and Bluetooth: tablets, RB-05, wireless sensors | No. USB 3 devices and cables are a known source of noise here |

## Where the noise comes from

| Source | What it looks like in a scan | Can reach |
|---|---|---|
| Switching supply: USB chargers, 12 V to 5 V converters, LED drivers | wide, strongest at low frequency | the VOR and radio bands first, sometimes GPS |
| Display and its video cable | lines at multiples of the pixel clock, with noise between them | every band |
| USB 3 device or cable | very wide, rising towards 2.4 GHz | GPS, Wi-Fi and Bluetooth |
| Computer board (Raspberry Pi, ESP32) | many lines from its clocks | every band |
| Ethernet cable | lines at multiples of 25 MHz, and at 125 MHz | the radio at 125.0 |
| Strobes and motors: flaps, trim, pumps | short bursts. A scan can miss them, so repeat it while they run | the radio |
| Ignition and alternator | not scanned, the engine is off | the radio and the audio |
| Another RTL-SDR or GPS receiver | a few weak lines | a receiver whose antenna is very close |

## Clocks

A clock makes signals at its own frequency and at every whole multiple of it. The table gives the
multiples that fall in the bands above. **It is arithmetic, not a measurement**: it shows where to look,
not that your device disturbs anything. The clock of your device may differ, and many chips make further
clocks inside.

| Clock, MHz | Where it is common | Multiples in the bands, MHz |
|---|---|---|
| 12 | USB devices, small controllers | 108 (9×), 120 (10×), 132 (11×), 1092 (91×), 1572 (131×), 1584 (132×) |
| 20 | pixel clock of some RB round displays | 120 (6×), 1580 (79×) |
| 24 | cameras, USB hubs | 120 (5×), 1584 (66×) |
| 25 | Ethernet | 125 (5×), 1575 (63×) |
| 27 | video | 108 (4×), 135 (5×), 1566 (58×) |
| 40 | ESP32 boards | 120 (3×) |
| 48 | USB | 1584 (33×) |
| 54 | Raspberry Pi 4 and 5 | 108 (2×), 1566 (29×) |
| 74.25 | HDMI at 720p | none |
| 148.5 | HDMI at 1080p, 60 pictures a second | none |

- **120.0 MHz collects four of these clocks**, 125.0 and 135.0 one each. If a channel you need is there,
  check it first.
- 25 MHz has a multiple only 0.42 MHz from the centre of GPS L1.
- "None" is only about the clock itself. The data on an HDMI cable is wide noise as well.
- Many devices spread their clock on purpose. The line then becomes a hump some hundred kHz wide, and
  the report calls it "wide".

To go from a finding to a clock: if the report says "one of a series", the spacing is the clock. For a
single line, divide its frequency by the clocks of your device and look for a whole number. The scan
resolves about 0.01 MHz, so a match within 0.02 MHz counts. At GPS many clocks match by chance: confirm
with the scan, by switching the device off.

## Your own radio and GPS

A voice radio also sends weak multiples of its channel. The 12th and the 13th can fall on GPS L1:

| Channel, MHz | Multiple | Closest to the centre of GPS |
|---|---|---|
| 120.42 - 121.95 | 13th | 121.186 |
| 130.46 - 132.11 | 12th | 131.285 |

If the GPS loses its fix only while you transmit on such channels, suspect this and not a device in the
cockpit. More distance between the two antennas helps, and there are filters for the radio's antenna
cable. An emergency beacon can send the multiples again from its own antenna. Installation manuals of
certified GPS equipment and FAA AC 20-138 describe a test for it: follow the manual of your equipment.
The scanner must be unplugged during any transmission.

## Reliability of the devices themselves

Interference that stops a device, and not only its reception, comes nearly always from a strong nearby
source and enters through the wires. The scanner does not measure this.

| Source | What can happen | More exposed |
|---|---|---|
| Voice radio, 118 - 137 MHz, a few watts | jumps in values, false touches, restarts | long sensor wires, unshielded USB, touch screens |
| Transponder, 1090 MHz, short strong pulses | errors at a steady rhythm | boards and antennas beside the transponder antenna |
| Phones and tablets, 700 - 2600 MHz | buzzing in the audio, errors in a sensor | audio wires, sensors within some 10 cm |
| Starter, pumps, strobes: not a frequency but voltage dips and spikes | restarts, damaged memory cards | anything on the same supply without protection |
| Magnets and direct current: no radio frequency at all | wrong heading | compass and magnetometer |

A restart when the starter or a pump runs is a supply problem. Ferrites do not cure it.

## Sources

- Bands and data channels: EASA, [ADS-L questions and answers](https://www.easa.europa.eu/en/the-agency/faqs/automatic-dependent-surveillance-light-ads-l).
- Radio and GPS: FAA [AC 20-138D](https://www.faa.gov/documentLibrary/media/Advisory_Circular/AC_20-138D.pdf);
  filters and beacons: [installation manual of the Garmin GDL 90](https://www.manualslib.com/manual/1540953/Garmin-Gdl-90.html?page=52).
- USB 3: Intel, [white paper on USB 3.0 interference at 2.4 GHz](https://www.intel.com/content/www/us/en/content-details/841692/usb-3-0-radio-frequency-interference-impact-on-2-4-ghz-wireless-devices-white-paper.html);
  GPS near a Raspberry Pi 4 with USB 3: [a user's report](https://discuss.ardupilot.org/t/gps-glitching-after-plugging-in-usb-cable-from-raspberry-pi-4/62426).
- LED lights and VHF: [ARRL on the US Coast Guard's warning](https://www.arrl.org/news/us-coast-guard-warns-of-led-lighting-interference-to-marine-radios-ais-reception).
- USB chargers in aircraft: [builders' notes](https://www.rv10.org/wiki/USB_Charge_Ports).
- The clocks, and the parts of the tables without a source here, are general engineering knowledge. None
  of it was measured with this tool yet.
