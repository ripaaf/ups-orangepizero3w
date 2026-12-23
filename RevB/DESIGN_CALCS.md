# Rev B — design calculations

All equations are from the vendor datasheets; every value is also checked with tolerances in
`sim/sim_analysis.py` (Monte Carlo, 200 000 samples) and/or simulated in ngspice.

## USB-C input (STUSB4500L + Q1)
* STUSB4500L powered from VBUS (VSYS = GND, saves 110–160 µA), I²C 0x28, CC1DB/CC2DB tied to CC for dead-battery mode.
* Q1 STL9P3LLH6 (P-MOS, 30 V, 9 A) switched by VBUS_EN_SNK (open drain):
  Vsg = VBUS · R3/(R3+R4) = 5 V · 100k/110k = **4.6 V** (simulated 4.29 V with 0.15 Ω cable at 2.5 A).
* Soft turn-on: C5 = 100 nF gate–source → inrush **1.3 A peak**, VBUS rise 0.4 ms (simulated; 4.5 A with the 10 nF first draft).
* ESD: ESDA25P35 on CC1/CC2, ESDA7P120 on VBUS_RAW.

## Input current limit (BQ25895 ILIM pin)
IINMAX = KILIM / R_ILIM, KILIM = 320 / 355 / 390 (min/typ/max). D+/D− are shorted (DCP → register 3.25 A),
so the ILIM pin sets the real limit, chosen by the MCU from the Type-C advertisement (RP_1A5 / RP_3A flags):

| Source | R_ILIM | Range (incl. 1 % R, KILIM, AO3400A Ron) |
|---|---|---|
| default USB | R7 = 560 Ω | 0.57 – 0.70 A |
| 1.5 A | R7 ∥ R8 (523 Ω) | 1.17 – 1.46 A |
| 3.0 A | R7 ∥ R9 (178 Ω) | 2.35 – 2.91 A |

## Charger (BQ25895)
* L1 = 1.0 µH (datasheet recommendation; Rev A used 2.2 µH), IHLP-2525CZ, Isat ≫ 5 A.
* SYS ≥ 20 µF (2 × 10 µF + 100 nF), PMID 2 × 10 µF, BTST 47 nF, REGN 4.7 µF.
* Defaults kept (work without I²C): ICHG 2.048 A, VREG 4.208 V, SYS_MIN 3.5 V. The MCU only disables the I²C watchdog.
* TS: RT1 = 5.23 k, RT2 = 30.1 k with 103AT (B = 3435): charging stops below **1.1 °C**, JEITA reduction above **39.7 °C**,
  cut-off **44.5 °C**. JP1 2–3 selects a fixed 10 k (TS = 58.9 % REGN) for packs without NTC; an open NTC reads as "cold" → no charging.

## Boost (TPS61088), 5.12 V
* VOUT = 1.204 V · (1 + 182k/56k) = **5.117 V** (4.99 – 5.25 V worst case).
* fsw = 1 / (R_FSW · 23 pF / 4 + 89 ns · VOUT/VIN), R_FSW = 267 k (FSW → SW) → **593 – 608 kHz**; simulated 581 kHz.
* Forced PWM (MODE = GND via R21 0 Ω): ILIM = 1.19·10⁶ / 120 k − 1.6 = 8.3 A (min 7.0 A) > worst peak 6.84 A (3.0 V in, 3 A out).
* L2 = 1.2 µH XGL6030 (Isat ≈ 11 A > max limit 9.6 A).
* Soft start: Css = 47 nF → t = Css · 1.204 V / 5 µA = **11.3 ms**.
* Compensation (datasheet eq. 18 + loop model incl. 100 µF on the Pi): R25 = 33 k, C24 = 3.3 nF →
  fc = 10 – 14 kHz (< fRHPZ/5 = 15.5 kHz worst case, < fsw/10), phase margin ≥ 80 °.
  Simulated 0.3 → 3 A step: −0.27 V / +0.27 V (worst case, 3.0 V battery).

## eFuse (TPS259470A)
* UVLO/OVLO divider R28 499 k / R29 37.4 k / R30 143 k:
  UVLO = 1.20 · ΣR / (R29+R30) = **4.40 – 4.67 V**, OVLO = 1.20 · ΣR / R30 = **5.54 – 5.90 V**.
  UVLO is above the boost pass-through voltage (≤ 4.1 V) so 5 V_OUT stays off while the boost is disabled.
* Current limit R_ILM = 909 Ω → 3334/909 = 3.67 A (3.27 – 4.08 A); IMON 0.165 V/A to the MCU ADC.
* dV/dt: C32 = 8.2 nF → 2000/8200 = 0.24 V/ms (21 ms ramp, 1.43 A peak into the Pi's 100 µF + boot load, simulated).
* ITIMER C33 = 1.2 nF → 1.51 V · 1.2 nF / 1.8 µA ≈ 1 ms over-current blanking; auto-retry 110 ms.

## Battery path
* Worst battery current: 5.12 V · 3 A / (3.0 V · 0.87) ≈ **5.9 A** → XT30 (15 A), 10 A fuse (×1.4 margin = 8.3 A), BATFET OCP 9 A.
* MCU battery divider 470 k / 470 k (4 µA), 100 nF hold cap for the ADC sample.

* Copper (`sim/pcb_ir.py`, solved on the routed board): XT30 → fuse → charger → SYS → L2 → boost and back
  through GND = 12 mΩ, **71 mV at 5.9 A**; boost → eFuse → Pi pins = 5.8 mΩ, 17 mV at 3 A.

## Supervisor
* MCP1700-3.3 (1.6 µA Iq) from SYS powers MCU + RTC + gauge pull-ups; standby total ≈ 69 µA.
* I²C: local bus 2.2 k (rise 205 ns), Pi side 3.3 k (224 ns), BSS138 isolators gated by the Pi's 3V3 so an
  unpowered Pi is never back-fed and the MCU can master the local bus while the Pi is off.
* MCU_SHDN_REQ is only driven high while PI_ALIVE is high (no back-powering of the Pi's GPIO).
