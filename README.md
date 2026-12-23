# Orange Pi Zero 3W UPS

A battery backup HAT for the **Orange Pi Zero 3W**. Plug in USB-C and it powers the Pi while it charges a
single Li-ion/LiPo cell. Pull the plug and the Pi keeps running. When the battery gets low, the Pi shuts
down cleanly before the power is cut.

![Top view of the Rev B board](RevB/docs/images/board_iso_top.png)

> [!WARNING]
> **Not built yet.** Rev B is fully designed, routed and simulated, but nobody has assembled or measured a
> board. The pictures are 3D renders, not photos. Order one prototype and follow [Bring-up](#5-bring-up)
> before you connect a Pi you care about.

**Contents:** [Features](#features) · [Pictures](#pictures) · [How it works](#how-it-works) ·
[Specifications](#specifications) · [Pinout](#pinout) · [Build one](#build-one) · [Use it](#use-it) ·
[Simulation results](#simulation-results) · [Schematic and layers](#schematic-and-layers) ·
[Change the design](#change-the-design) · [Rev A](#rev-a) · [License](#license)

## Features

- **No gap when USB is unplugged.** The Pi always runs from the same 5 V boost converter, so there is no switch-over.
- **USB-C input that respects the charger.** The board reads what the source offers (0.5, 1.5 or 3 A) and stays below it.
- **2 A charging** with battery temperature monitoring, plus a solder jumper for packs without a sensor.
- **Clean shutdown.** On low battery, a button press or a power-loss timer, the Pi is asked to shut down first. 5 V is cut afterwards.
- **Starts again by itself** when USB power returns.
- **Watchdog.** If the Pi hangs, the UPS can power-cycle it.
- **Real-time clock** with an alarm that can wake the Pi from off.
- **Battery percentage, voltage and current** over I²C, on four LEDs and in a small command line tool.
- **Protected output:** current limit, under- and over-voltage cut-off, soft start and reverse-current blocking.
- **Extra 5 V connector** for a fan or another small load.

## Pictures

| Top | Bottom |
|---|---|
| ![Top side](RevB/docs/images/board_top.png) | ![Bottom side](RevB/docs/images/board_bottom.png) |
| Battery, USB-C, button, LEDs and power parts | 40-pin socket for the Pi, supervisor chip, clock and fuel gauge |

![Bottom view with the 40-pin socket](RevB/docs/images/board_iso_bottom.png)

<sub>KiCad has no 3D model for five parts. In these renders the USB-C connector is a similar model from another
maker, and the battery connector, fuse, U3 and U8 are simplified shapes.</sub>

## How it works

```mermaid
flowchart LR
    USB["USB-C<br/>5 V, up to 3 A"] --> PD["STUSB4500L<br/>+ input switch"]
    PD --> CHG["BQ25895<br/>charger and power path"]
    BAT["1S Li-ion / LiPo<br/>XT30, 10 A fuse"] <--> CHG
    CHG -- "SYS 3.5 to 4.2 V" --> BOOST["TPS61088<br/>5.12 V boost"]
    BOOST --> FUSE["TPS259470A<br/>eFuse"]
    FUSE --> PI["Orange Pi Zero 3W<br/>header pins 2 and 4"]
    FUSE --> AUX["AUX 5 V"]
    MCU["ATtiny1617<br/>supervisor"] -. "on / off" .-> BOOST
    MCU -. "input limit" .-> CHG
    MCU <-. "I2C + 3 GPIO" .-> PI
    RTC["PCF85063A<br/>clock"] -. alarm .-> MCU
    GAUGE["MAX17048<br/>fuel gauge"] -. alert .-> MCU
```

USB and battery both feed one internal rail (SYS), and the boost converter makes 5 V from that rail. When USB
goes away, the battery takes over SYS and the 5 V output does not notice.

A small microcontroller handles the button, the LEDs and the shutdown sequence:

```mermaid
sequenceDiagram
    participant U as UPS
    participant P as Orange Pi
    P->>U: PI_ALIVE high (daemon is running)
    Note over U: battery low, button held, or timer expired
    U->>P: PI_SHDN_REQ high
    P->>P: systemctl poweroff
    P->>U: "halted" over I2C (last step of shutdown)
    Note over U: waits 8 s, then cuts 5 V
    Note over U: USB power returns: 5 V on again
```

A normal `reboot` keeps the 5 V on.

## Specifications

Values are calculated or simulated, not measured.

| | |
|---|---|
| Size | 65 × 32 mm, 4 layers, four M2.5 holes |
| Input | USB-C, 5 V |
| Input current limit | 0.57–0.70 A, 1.17–1.46 A or 2.35–2.91 A, depending on the source |
| Battery | one Li-ion/LiPo cell (4.2 V full), XT30 connector |
| Charge current | 2 A maximum, less when the Pi needs the input power |
| Charging temperature | about 1 °C to 44.5 °C with a 10 kΩ 103AT sensor |
| Output | 5.12 V nominal, designed for 3 A in total (Pi + AUX) |
| Output current limit | 3.3–4.1 A |
| Efficiency of the 5 V stage | about 94 % at 1 A, 90 % at 3 A (3.7 V battery) |
| Battery drain with the Pi off | about 69 µA |

**Estimated run time**

| Battery | Idle (0.45 A) | Typical (0.9 A) | Heavy load (2 A) |
|---|---|---|---|
| 2000 mAh | 2 h 44 min | 1 h 22 min | 36 min |
| 3000 mAh | 4 h 6 min | 2 h 4 min | 54 min |
| 5000 mAh | 6 h 50 min | 3 h 26 min | 1 h 31 min |
| 10000 mAh | 13 h 40 min | 6 h 52 min | 3 h 1 min |

> [!CAUTION]
> At low battery and full load the cell delivers up to **5.9 A**. Use a cell rated for that current, with
> built-in protection. Never connect a pack with more than one cell in series.

## Pinout

The UPS uses these pins of the 40-pin header. The others are not connected.

| Pin | Name | Direction | Purpose |
|---|---|---|---|
| 1, 17 | 3V3 | Pi → UPS | switches the I²C link on while the Pi has power |
| 2, 4 | 5V | UPS → Pi | power for the Pi |
| 3, 5 | SDA, SCL | both | I²C |
| 7 | PI_UPS_INT_N | UPS → Pi | low when something changed (optional) |
| 11 | PI_SHDN_REQ | UPS → Pi | high = please shut down |
| 13 | PI_ALIVE | Pi → UPS | high while the system is running |
| 6, 9, 14, 20, 25, 30, 34, 39 | GND | | ground |

| I²C address | Device |
|---|---|
| `0x28` | STUSB4500L, USB-C controller |
| `0x36` | MAX17048, fuel gauge |
| `0x51` | PCF85063A, real-time clock |
| `0x57` | UPS supervisor |
| `0x6A` | BQ25895, charger |

| Connector | Use |
|---|---|
| J1 | USB-C power input |
| J2 | battery, XT30. **The square pad marked "−" is negative** |
| J3 | battery temperature sensor (NTC), JST-PH |
| J4 | programming pads: GND, 3V3, UPDI |
| J5 | 40-pin female socket on the bottom |
| J6 | extra 5 V output, JST-PH |

## Build one

### 1. Order the board

Upload the files in [`RevB/build/gerbers`](RevB/build/gerbers) to a PCB maker with these settings:

- 65 × 32 mm, 4 layers, 1.6 mm thick, 1 oz outer and 0.5 oz inner copper
- 0.15 mm minimum track and gap
- 0.2 mm smallest drill (thermal vias under U2 and U4). Check that your maker accepts it
- tented or plugged vias under U1 and U7

### 2. Get it assembled

Use [`bom.csv`](RevB/build/bom.csv) and [`positions.csv`](RevB/build/positions.csv). There are parts on both
sides, and several chips have pads underneath, so machine assembly is easier than hand soldering. Check the
rotation of U1–U8, Q1 and the LEDs in the preview. Leave out parts marked DNP.

<details>
<summary>Main parts</summary>

| Ref | Part | Job |
|---|---|---|
| U1 | STUSB4500L | USB-C controller |
| U2 | BQ25895 | charger and power path |
| U3 | MAX17048 | fuel gauge |
| U4 | TPS61088 | 5 V boost converter |
| U5 | TPS259470A | output eFuse |
| U6 | MCP1700-3.3 | always-on 3.3 V |
| U7 | ATtiny1617 | supervisor |
| U8 | PCF85063A | real-time clock |
| Q1 | STL9P3LLH6 | input switch |
| L1 | 1.0 µH, IHLP-2525CZ | charger inductor |
| L2 | 1.2 µH, XGL6030 | boost inductor |
| F1 | 10 A fast | battery fuse |

</details>

### 3. Mount it

The UPS sits **on top of the Pi**, with the 40-pin socket facing down. Use M2.5 spacers of at least 11 mm.

### 4. Flash the supervisor

Connect a SerialUPDI adapter to J4 and power the board. Change `COM5` to your port:

```
cd RevB/firmware
pymcuprog write -t uart -u COM5 -d attiny1617 -f ups_fw.hex --erase --verify
```

### 5. Bring-up

Do this **before** the Pi is attached:

1. Leave the battery off. Plug in a 5 V / 3 A USB-C supply. Test pad VBUS should read about 5 V, SYS 3.6–4.2 V and 3V3 3.3 V.
2. Flash the supervisor (step 4).
3. Unplug USB. Check the polarity of the battery plug with a multimeter, then connect the battery.
4. Press the button. The green LED turns on and the 5V test pad should read about 5.1 V.
5. Hold the button for 8 seconds to switch off, then mount the Pi.

### 6. Install the software on the Pi

```sh
git clone https://github.com/ripaaf/ups-orangepizero3w.git
cd ups-orangepizero3w/RevB/pi
sudo sh install.sh
```

Then find the I²C bus and the GPIO lines of header pins 13, 11 and 7. They depend on your OS image:

```sh
i2cdetect -y 1     # the right bus shows 57
gpioinfo           # line numbers or names
```

Enter them in `/etc/opi-ups.conf`, restart the service and check that the UPS answers:

```sh
sudo systemctl restart opi-ups
sudo opi_ups.py status
```

## Use it

### Button

| Action | Result |
|---|---|
| Short press while off | power on, and show the battery level for 5 s |
| Hold 2 s while on | clean shutdown, then 5 V off |
| Hold 8 s | force off |
| Short press after an output fault | clear the fault |

### LEDs

| LED | Meaning |
|---|---|
| Blue 1–4 | battery level. The next LED blinks while charging |
| All blue, fast blink | shutdown in progress |
| Blue 1, very fast blink | output fault (overload or short circuit) |
| Orange | charging |
| Green | 5 V output is on |

### Command line

```sh
sudo opi_ups.py status                # battery, input, output, last power-off reason
sudo opi_ups.py status --json         # the same for scripts
sudo opi_ups.py shutdown              # shut down, then cut 5 V
sudo opi_ups.py cycle                 # shut down, 5 V off for 5 s, start again
sudo opi_ups.py set lowbat_mv 3400    # shut down below 3.40 V
sudo opi_ups.py set powerloss_s 60    # shut down after 60 s without USB
```

| Setting | Default | Meaning |
|---|---|---|
| `auto_on_usb` | 1 | switch on when USB is plugged in |
| `auto_restart` | 1 | switch on again after a low-battery or power-loss shutdown |
| `btn_shutdown` | 1 | holding the button for 2 s shuts down |
| `rtc_wake` | 1 | a clock alarm switches the Pi on |
| `lowbat_mv` | 3300 | low-battery shutdown voltage |
| `restart_mv` | 3600 | battery voltage needed for the automatic restart |
| `powerloss_s` | 0 | shut down after this many seconds (up to 255) on battery, 0 = off |
| `off_delay_s` | 8 | time between "halted" and 5 V off |
| `wdt_s` | 30 | watchdog. Set it in `/etc/opi-ups.conf`, 0 = off |

Settings made with `set` are lost when the supervisor loses power (USB and battery both removed).

<details>
<summary>I²C register map (address 0x57)</summary>

| Register | Access | Content |
|---|---|---|
| `0x00` | R | ID, always `0x57` |
| `0x01` | R | firmware version |
| `0x02` | R | state: 0 off, 1 booting, 2 running, 3 shutdown requested, 4 waiting for halt, 5 power cycle, 6 fault |
| `0x03` | R | flags, bit 0–7: USB, charging, low battery, eFuse fault, Pi alive, shutdown request, alert, output on |
| `0x04`–`0x05` | R | battery voltage, mV, low byte first |
| `0x06`–`0x07` | R | USB voltage, mV |
| `0x08`–`0x09` | R | output current, mA |
| `0x0A` | R | battery level, % |
| `0x0B` | R | input limit: 0 = 0.5 A, 1 = 1.5 A, 2 = 3 A, 3 = no input |
| `0x0C` | R | reason of the last power-off |
| `0x0D` | R | reason of the pending shutdown |
| `0x10` | W | command: `0xA5` shutdown, `0xC3` power cycle, `0xB2` halted, `0x3C` detach, `0x5A` clear fault |
| `0x11` | R/W | config bits 0–3: auto_on_usb, auto_restart, btn_shutdown, rtc_wake |
| `0x12` | R/W | low-battery level, mV / 20 |
| `0x13` | R/W | power-loss timer, s |
| `0x14` | R/W | watchdog timeout, s |
| `0x15` | W | watchdog kick |
| `0x16` | R/W | off delay, s |
| `0x17` | R/W | restart level, mV / 20 |

</details>

## Simulation results

| Check | Result |
|---|---|
| Electrical rules and design rules in KiCad | 0 errors, 0 unconnected, schematic and PCB match |
| Component tolerances | 22 of 22 checks pass |
| 5 V converter, load step 0.3 A → 3 A | dips to 4.84 V, recovers |
| 5 V converter ripple at 2 A | 22 mV |
| USB unplugged with the Pi drawing 2 A | SYS stays at 3.44 V or higher, so no 5 V dropout |
| Copper resistance of the routed board | battery path loses 71 mV at 5.9 A |
| Supervisor firmware | 13 scenarios, 33 of 33 checks pass |

**A full power cut, simulated with the real firmware code:** start on battery, charge from USB, unplug, run until
the battery is low, shut down cleanly, and restart when USB returns.

![Firmware simulation](RevB/sim/results/fwsim_s1.png)

| 5 V output during a sudden 3 A load | Efficiency |
|---|---|
| ![Load step](RevB/sim/results/boost_load_step.png) | ![Efficiency](RevB/sim/results/boost_efficiency.png) |

| USB unplugged at 2 A | Soft start into the Pi |
|---|---|
| ![USB unplug](RevB/sim/results/usb_unplug.png) | ![Soft start](RevB/sim/results/efuse_softstart.png) |

More plots are in [`RevB/sim/results`](RevB/sim/results), and the calculations are in
[`DESIGN_CALCS.md`](RevB/DESIGN_CALCS.md).

**Known limits**

- Simulations use models built from datasheet values. Heat, radio noise and real parts still need a prototype.
- The board keeps copper away from the Orange Pi's Wi-Fi antenna, but the USB-C connector sits right next to it. Compare Wi-Fi signal strength with and without the UPS.

## Schematic and layers

The full schematic is in [`schematic.pdf`](RevB/build/schematic.pdf).

<details>
<summary>Schematic pages</summary>

**USB-C input**
![USB-C input](RevB/docs/images/sch_usb_input.png)

**Charger and power path**
![Charger](RevB/docs/images/sch_charger.png)

**Battery and fuel gauge**
![Battery](RevB/docs/images/sch_battery.png)

**5 V boost and eFuse**
![Boost and eFuse](RevB/docs/images/sch_boost_efuse.png)

**Supervisor, clock and I²C**
![Supervisor](RevB/docs/images/sch_supervisor.png)

**Header and connectors**
![Header](RevB/docs/images/sch_header.png)

</details>

<details>
<summary>PCB copper layers</summary>

| 1: parts and power | 2: ground |
|---|---|
| ![Layer 1](RevB/docs/images/layer_1_front.png) | ![Layer 2](RevB/docs/images/layer_2_gnd.png) |

| 3: signals and power | 4: signals (seen from the top) |
|---|---|
| ![Layer 3](RevB/docs/images/layer_3_inner.png) | ![Layer 4](RevB/docs/images/layer_4_back.png) |

</details>

## Change the design

Open [`RevB/OPI3W_UPS_RevB.kicad_pro`](RevB/OPI3W_UPS_RevB.kicad_pro) in KiCad 9.

The schematic and PCB are generated from [`RevB/tools/design.py`](RevB/tools/design.py). Edit that file for
lasting changes, because running the scripts again overwrites edits made in KiCad. The commands and the full
list of checks are in [`RevB/README.md`](RevB/README.md).

| Folder | Content |
|---|---|
| [`RevB/`](RevB) | KiCad project of the current design |
| [`RevB/build/`](RevB/build) | gerbers, parts list, placement, schematic PDF, reports |
| [`RevB/firmware/`](RevB/firmware) | ATtiny1617 firmware |
| [`RevB/pi/`](RevB/pi) | software for the Orange Pi |
| [`RevB/sim/`](RevB/sim) | simulations and results |
| [`RevB/tools/`](RevB/tools) | scripts that generate and check the board |

## Rev A

The files in the main folder (`OrangePi_Zero3W_UPS_RevA.*`) are the first version. It was never finished and is
kept for reference only. **Do not order it.**

## License

[MIT](LICENSE)
