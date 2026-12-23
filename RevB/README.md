# OPI3W UPS — Rev B

Technical notes for the design. For an overview, pictures, build steps and usage see the
[main README](../README.md).

![Rev B](docs/images/board_iso_top.png)

Online UPS HAT for the **Orange Pi Zero 3W** (Raspberry-Pi-Zero form factor, 65 × 32 mm,
same mounting holes and 40-pin header position as Rev A). Rev A is left untouched in the
repository root; Rev B is a complete redesign generated from one source of truth
(`tools/design.py`) and verified by simulation, DRC and a copper-resistance solve.

> **Status:** design complete, ERC/DRC clean, simulated. No board has been built yet, so nothing
> here is measured on hardware. Build one prototype and follow *Bring-up* before relying on it.

**Mounting:** the UPS sits **on top of the Pi** like a normal HAT. The 40-pin female socket (J5) is
soldered on the **bottom** side; battery, USB-C, button and LEDs are on top. Use ≥ 11 mm M2.5 spacers.

## What it does

| Feature | How |
|---|---|
| Uninterrupted 5 V for the Pi | online topology: USB-C → BQ25895 NVDC power path → **SYS** → TPS61088 boost (5.12 V) → TPS259470A eFuse → header pins 2/4. USB unplug never interrupts 5 V (SYS hand-over simulated: min 3.44 V at 2 A load). |
| USB-C input, no PD negotiation needed | STUSB4500L sink controller + PMOS switch (soft turn-on, 1.3 A inrush peak). Reads the source's Type-C current advertisement. |
| Input current never exceeds what the source offers | BQ25895 ILIM pin network switched by the MCU from the STUSB4500L RP flags: 0.57–0.70 A (default USB), 1.17–1.46 A (1.5 A source), 2.35–2.91 A (3 A source). Monte-Carlo over KILIM tolerance. |
| 1S Li-ion/LiPo charger | BQ25895, 2.05 A charge, JEITA via 103AT NTC (charging window 1 °C … 44.5 °C), or a solder jumper for packs without NTC. |
| Battery connector & protection | XT30 (vertical), 10 A fuse, BQ25895 BATFET (9 A OCP). Worst-case battery current 5.9 A (3 A out at 3.0 V). |
| Fuel gauge | MAX17048 (I²C 0x36), alert line to the MCU/Pi. |
| Protected 5 V output | TPS259470A: 3.3–4.1 A current limit, UVLO 4.4–4.7 V, OVLO ≥ 5.54 V, reverse blocking, 0.24 V/ms soft start, fault flag. AUX 5 V JST-PH output. |
| Supervisor MCU (ATtiny1617) | power button (short / 2 s graceful / 8 s forced), auto-on on USB attach, auto-restart after a power-loss/low-battery shutdown, low-battery shutdown handshake with the Pi, Pi hang watchdog (power cycle), RTC alarm wake, eFuse fault latch, 4-LED battery gauge, input-limit control, I²C client 0x57. |
| RTC | PCF85063A (0x51) with alarm → wakes the Pi from off. |
| Shutdown handshake | PI_ALIVE (pin 13), PI_SHDN_REQ (pin 11), PI_UPS_INT_N (pin 7), `opi_ups.py` daemon + systemd-shutdown hook. A `reboot` keeps power; `poweroff` cuts 5 V 8 s after the kernel halts. |
| Standby | ≈ 69 µA from the battery with the Pi off (≈ 5 years on 3000 mAh, i.e. self-discharge dominates). |

Typical runtime (Pi drawing 0.9 A, conservative efficiency model): 2000 mAh ≈ 82 min,
3000 mAh ≈ 124 min, 5000 mAh ≈ 206 min. See `sim/results/analysis.json`.

## Repository layout

```
RevB/
  OPI3W_UPS_RevB.kicad_pro/.kicad_sch/.kicad_pcb   KiCad 9 project (6 hierarchical sheets)
  lib/                     project symbols, footprints and 3D models (paths use ${KIPRJMOD})
  tools/design.py          the design: every part, value, MPN and net
  tools/gen_sch.py         design.py -> schematic (+ symbol library)
  tools/check_design.py    schematic netlist == design.py (0 errors required)
  tools/gen_pcb.py         netlist -> placed PCB (footprints linked to schematic UUIDs)
  tools/route_pcb.py       rules, power pours, via arrays, routing (tools/router.c), GND plane + stitching
  tools/check_pcb.py       DRC + schematic parity, renders, gerbers (--fab)
  sim/                     ngspice + Python + C simulations, results/ = plots & JSON
  firmware/                ATtiny1617 firmware (ups_logic.c is shared with the simulator)
  pi/                      Orange Pi daemon, CLI, systemd unit, shutdown hook, installer
  docs/images/             pictures for the READMEs (tools/render_docs.py)
  build/                   generated: schematic.pdf, netlist, ERC/DRC reports, BOM, renders
```

Regenerate everything:

```powershell
python tools/gen_sch.py; python tools/check_design.py
& "C:/Program Files/KiCad/9.0/bin/kicad-cli.exe" sch erc OPI3W_UPS_RevB.kicad_sch -o build/erc.rpt
& "C:/Program Files/KiCad/9.0/bin/kicad-cli.exe" sch export netlist OPI3W_UPS_RevB.kicad_sch -o build/netlist.net
& "C:/Program Files/KiCad/9.0/bin/python.exe" tools/route_pcb.py 250      # places, then routes (needs gcc)
python tools/check_pcb.py --fab; python sim/pcb_ir.py; python tools/render_docs.py
```

`route_pcb.py` rewrites the board file: hand edits made in KiCad are lost when it is run again.

## Verification summary

| Check | Result |
|---|---|
| ERC | 0 violations |
| Schematic vs design.py netlist | 143 parts, 85 nets, 0 errors |
| Design-margin analysis (`sim/sim_analysis.py`, Monte Carlo) | 22 / 22 pass |
| Power-path SPICE (`sim/sim_power.py`) | USB attach, eFuse soft-start, USB unplug at full load: pass |
| Boost converter SPICE (`sim/sim_boost.py`) | fsw 581 kHz (design 600), ripple 22 mV, 0.3→3 A step: −0.27 V / +0.27 V (stays inside 4.84–5.38 V, below eFuse OVLO), phase margin ≥ 80° (model), fc 10–14 kHz |
| Firmware system simulation (`sim/fw_sim.c`, real firmware logic) | 13 scenarios, 33 / 33 checks, never removes 5 V from a running OS |
| Firmware build (avr-gcc, ATtiny1617) | 5.7 kB flash / 142 B RAM, no warnings |
| PCB DRC + schematic parity (`tools/check_pcb.py`) | 0 violations, 0 unconnected, 0 parity differences |
| Copper resistance (`sim/pcb_ir.py`, all layers + vias) | 13 / 13 high-current paths pass; battery loop 71 mV at 5.9 A |
| Header pin positions, polarity of J2/J6/LEDs/ESD/PMOS | asserted by `gen_pcb.py` / `check_design.py` |

### Bugs found by the simulations and fixed in the design
* ILIM resistors of the first draft allowed up to 3.01 A on a 3 A port → re-dimensioned.
* NTC network: thresholds re-checked against the datasheet table (cold 1 °C, warm 40 °C, cut-off 44.5 °C).
* OVLO of the eFuse could trip on a load release (overshoot 5.62 V vs OVLO 5.54 V) → boost
  compensation re-designed (R25 10 k → 33 k, C24 4.7 n → 3.3 n), OVLO divider re-dimensioned.
* Local I²C rise time 438 ns (> 300 ns fast-mode) → pull-ups 2.2 k / 3.3 k.
* PMOS gate drive only 3.6 V → R4 22 k → 10 k; inrush 4.5 A → C5 10 n → 100 n (1.3 A).
* Firmware: watchdog fired during a Pi reboot; start on an empty pack from a 0.5 A port
  drained the battery; low-battery detection ignored weak USB ports; on/off cycling on a
  weak port; stopping the daemon by hand would have cut power after 2 min — all fixed and
  covered by scenarios.

Found during layout and fixed:
* The XT30 footprint has pad 1 = **−**; the schematic had pad 1 = BAT+ (battery would have been reversed).
* The header was a top-side part, but the Pi cannot fit above the XT30 → socket moved to the bottom.
* BQ25895 REGN/BTST/PMID and TPS61088 BOOT capacitors sat up to 7 mm from their pins → moved next to them.
* Rev A's copper keepout over the Orange Pi's Wi-Fi antenna was missing in Rev B → added on all four layers.
  It ends at the USB-C connector, 1.75 mm short of the Rev A area.
* eFuse IN/OUT pads faced the wrong way for the 5 V flow → rotated; pour necks are reserved in the router.

## Ordering the PCB

65 × 32 mm, 4 layers, 1.6 mm, 1 oz outer / 0.5 oz inner, 0.15 mm track and gap, 0.5/0.3 mm vias, parts on
both sides. The exposed pads of U2 and U4 contain 0.2 mm thermal vias: check that your fab accepts 0.2 mm
drills (often a small surcharge). Vias in the exposed pads of U1 and U7 are 0.3 mm: ask for tented or
plugged vias. Files: `build/gerbers/`, `build/bom.csv`, `build/positions.csv`. Check part rotations in the
assembler's preview, especially U1–U8, Q1 and the LEDs. C25 and other parts marked DNP stay empty.

## Bring-up

1. Before fitting the battery: plug a 5 V/3 A USB-C supply, check TP1 VBUS ≈ 5 V, TP2 SYS ≈ 3.6–4.2 V,
   TP6 3V3_AON = 3.3 V.
2. Flash the MCU through the UPDI pads (J4, `GND / 3V3 / UPDI`) with a SerialUPDI adapter:
   `pymcuprog write -t uart -u COM5 -d attiny1617 -f firmware/ups_fw.hex --erase --verify`.
   (Without firmware the output can be forced on by closing solder jumper JP2 ALWAYS_ON.)
3. Measure the battery plug first: **square pad / "−" mark = negative**. Fit the battery (XT30), press the button: the Pi powers up.
4. On the Pi: `sudo sh pi/install.sh`, set the I²C bus and the three GPIO lines in
   `/etc/opi-ups.conf`, `sudo systemctl restart opi-ups`, `opi_ups.py status`.
5. Optional kernel drivers on the same bus: `bq25890_charger` (0x6A), `max17040_battery`
   (0x36, compatible `maxim,max17048`), `rtc-pcf85063` (0x51) via a device-tree overlay.

## Button & LEDs

| Action | Result |
|---|---|
| short press (off) | power on (also shows the battery gauge for 5 s) |
| hold 2 s (on) | graceful shutdown request → Pi powers off → 5 V cut |
| hold 8 s | forced off (emergency; the BQ25895 itself resets at 12 s) |
| short press in FAULT | clear an eFuse fault |

Blue LEDs 1–4: battery 25/50/75/100 %, the next LED blinks while charging; all blink
fast = shutdown pending; LED 1 blinks very fast = output fault. Orange = charging
(BQ25895 STAT), green = 5 V output on.

## I²C register map (0x57)
See `firmware/ups_logic.h` (`REG_*`). Status: state, flags, VBAT/VBUS/IOUT, SoC, input limit,
reason of last power-off. Config: auto-on, auto-restart, button shutdown, RTC wake, low-battery
level, power-loss shutdown timer, watchdog timeout, off delay, restart level.
Commands: shutdown `0xA5`, power-cycle `0xC3`, halt-notify `0xB2`, detach `0x3C`, clear fault `0x5A`.
