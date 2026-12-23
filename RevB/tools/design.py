"""
OrangePi Zero 3W UPS - Rev B
Single source of truth for the circuit: every part, its symbol, footprint,
value, part number and pin-to-net mapping.  gen_sch.py turns this into a
KiCad hierarchical schematic, gen_pcb.py into a board, and check_design.py
cross-checks the exported KiCad netlist against it.

Net naming: upper-case, rails are plain names (VBUS_RAW, SYS, BAT, ...),
active-low signals end in _N.  GND is the only ground net.
"""

PROJECT = "OPI3W_UPS_RevB"

# --------------------------------------------------------------------------
# symbol sources
# --------------------------------------------------------------------------
LIB = "UPS_RevB"          # project library (custom ICs)

def S(lib, name):
    return (lib, name)

SYM_R = S("Device", "R")
SYM_C = S("Device", "C")
SYM_L = S("Device", "L")
SYM_LED = S("Device", "LED")
SYM_FUSE = S("Device", "Fuse")
SYM_XTAL = S("Device", "Crystal")
SYM_NMOS_SMALL = S("Transistor_FET", "BSS138")
SYM_NMOS_SW = S("Transistor_FET", "AO3400A")
SYM_TP = S("Connector", "TestPoint")
SYM_JP2 = S("Jumper", "SolderJumper_2_Open")
SYM_JP3B12 = S("Jumper", "SolderJumper_3_Bridged12")
SYM_CONN2 = S("Connector_Generic", "Conn_01x02")
SYM_CONN3 = S("Connector_Generic", "Conn_01x03")
SYM_HDR40 = S("Connector_Generic", "Conn_02x20_Odd_Even")
SYM_USBC = S("Connector", "USB_C_Receptacle_USB2.0_16P")
SYM_SW = S("Switch", "SW_Push")
SYM_MCU = S("MCU_Microchip_ATtiny", "ATtiny1617-M")
SYM_RTC = S("Timer_RTC", "PCF85063ATL")
SYM_LDO = S("Regulator_Linear", "MCP1700x-330xxTT")
SYM_MH = S("Mechanical", "MountingHole")

FP_R0603 = "Resistor_SMD:R_0603_1608Metric"
FP_C0402 = "Capacitor_SMD:C_0402_1005Metric"
FP_C0603 = "Capacitor_SMD:C_0603_1608Metric"
FP_C0805 = "Capacitor_SMD:C_0805_2012Metric"
FP_C1206 = "Capacitor_SMD:C_1206_3216Metric"
FP_LED = "LED_SMD:LED_0603_1608Metric"
FP_SOT23 = "Package_TO_SOT_SMD:SOT-23"
FP_TP = "TestPoint:TestPoint_Pad_D1.0mm"

# --------------------------------------------------------------------------
# sheets
# --------------------------------------------------------------------------
SHEETS = [
    ("input",   "USB-C Input & Protection"),
    ("charger", "Charger & Power Path (BQ25895)"),
    ("battery", "Battery, Fuel Gauge & Fuse"),
    ("boost",   "5V Boost & Output eFuse"),
    ("mcu",     "Supervisor MCU, RTC & I2C Isolation"),
    ("header",  "Orange Pi 40-pin Header, Connectors & Test Points"),
]

PARTS = []

def part(sheet, ref, sym, value, fp, pins, mpn="", mfr="", desc="", dnp=False, nc=(), extra=None):
    PARTS.append(dict(sheet=sheet, ref=ref, sym=sym, value=value, fp=fp, pins=dict(pins),
                      mpn=mpn, mfr=mfr, desc=desc, dnp=dnp, nc=list(nc), extra=extra or {}))

def R(sheet, ref, value, a, b, mpn="", fp=FP_R0603, dnp=False, desc=""):
    part(sheet, ref, SYM_R, value, fp, {"1": a, "2": b}, mpn=mpn or "generic 1% thick film", dnp=dnp, desc=desc)

def C(sheet, ref, value, a, b, fp=FP_C0603, mpn="", dnp=False, desc=""):
    part(sheet, ref, SYM_C, value, fp, {"1": a, "2": b}, mpn=mpn or "X7R/X5R MLCC", dnp=dnp, desc=desc)

# ==========================================================================
# Sheet 1: USB-C input
# ==========================================================================
sh = "input"
part(sh, "J1", SYM_USBC, "USB-C 5V IN", "Connector_USB:USB_C_Receptacle_JAE_DX07S016JA1R1500",
     {"A1": "GND", "A12": "GND", "B1": "GND", "B12": "GND", "S1": "GND",
      "A4": "VBUS_RAW", "A9": "VBUS_RAW", "B4": "VBUS_RAW", "B9": "VBUS_RAW",
      "A5": "CC1", "B5": "CC2"},
     nc=["A6", "A7", "B6", "B7", "A8", "B8"],
     mpn="DX07S016JA1R1500", mfr="JAE", desc="USB-C receptacle, power + CC only (D+/D- unused)")
part(sh, "D1", (LIB, "ESDA25P35-1U1M"), "ESDA25P35-1U1M", "UPS_RevB:ESDA25P35-1U1M",
     {"C": "CC1", "A": "GND"}, mpn="ESDA25P35-1U1M", mfr="STMicroelectronics", desc="CC1 TVS (short-to-VBUS safe)")
part(sh, "D2", (LIB, "ESDA25P35-1U1M"), "ESDA25P35-1U1M", "UPS_RevB:ESDA25P35-1U1M",
     {"C": "CC2", "A": "GND"}, mpn="ESDA25P35-1U1M", mfr="STMicroelectronics", desc="CC2 TVS")
part(sh, "D3", (LIB, "ESDA7P120-1U1M"), "ESDA7P120-1U1M", "UPS_RevB:ESDA7P120-1U1M",
     {"1": "VBUS_RAW", "2": "GND"}, mpn="ESDA7P120-1U1M", mfr="STMicroelectronics", desc="VBUS surge TVS")
C(sh, "C1", "4.7uF 25V", "VBUS_RAW", "GND", fp=FP_C0805, mpn="GRM21BR61E475KA12L", desc="VBUS bulk (cSnkBulk < 10uF)")
C(sh, "C2", "100nF 50V", "VBUS_RAW", "GND", mpn="GRM188R71H104KA93D")
part(sh, "U1", (LIB, "STUSB4500LQTR"), "STUSB4500LQTR", "Package_DFN_QFN:QFN-24-1EP_4x4mm_P0.5mm_EP2.7x2.7mm",
     {"1": "CC1", "2": "CC1", "4": "CC2", "5": "CC2", "3": "GND", "6": "GND",
      "7": "SCL_L", "8": "SDA_L", "9": "STUSB_DISCH", "10": "GND", "12": "GND", "13": "GND",
      "14": "RP_1A5_N", "16": "VBUS_EN_N", "18": "STUSB_VSENSE", "20": "RP_3A_N",
      "21": "STUSB_V1V2", "22": "GND", "23": "STUSB_V2V7", "24": "VBUS_RAW", "25": "GND"},
     nc=["11", "15", "17", "19"],
     mpn="STUSB4500LQTR", mfr="STMicroelectronics",
     desc="USB-C 5V sink controller, dead-battery mode, I2C 0x28, drives VBUS PMOS")
C(sh, "C3", "1uF", "STUSB_V1V2", "GND", mpn="GRM188R61E105KA12D")
C(sh, "C4", "1uF", "STUSB_V2V7", "GND", mpn="GRM188R61E105KA12D")
R(sh, "R1", "1k", "VBUS_RAW", "STUSB_VSENSE", desc="VBUS_VS_DISCH series R (<50mA)")
R(sh, "R2", "1k", "VBUS", "STUSB_DISCH", desc="DISCH series R (<500mA)")
part(sh, "Q1", (LIB, "STL9P3LLH6"), "STL9P3LLH6", "UPS_RevB:STL9P3LLH6_PowerFLAT3.3",
     {"1": "VBUS_RAW", "2": "VBUS_RAW", "3": "VBUS_RAW", "4": "VBUS_GATE",
      "5": "VBUS", "5_1": "VBUS", "5_2": "VBUS"},
     mpn="STL9P3LLH6", mfr="STMicroelectronics", desc="-30V P-MOSFET VBUS switch")
R(sh, "R3", "100k", "VBUS_RAW", "VBUS_GATE", desc="PMOS gate pull-up (off by default)")
R(sh, "R4", "10k", "VBUS_GATE", "VBUS_EN_N", desc="Vgs = -4.6V when STUSB enables sink path")
C(sh, "C5", "100nF", "VBUS_RAW", "VBUS_GATE", mpn="GRM188R71H104KA93D", desc="PMOS soft turn-on: inrush 1.3A pk, 0.4ms (sim)")

# ==========================================================================
# Sheet 2: charger BQ25895
# ==========================================================================
sh = "charger"
part(sh, "U2", (LIB, "BQ25895RTWR"), "BQ25895RTWR", "Package_DFN_QFN:QFN-24-1EP_4x4mm_P0.5mm_EP2.6x2.6mm_ThermalVias",
     {"1": "VBUS", "2": "BC12_DPDM", "3": "BC12_DPDM", "4": "CHG_STAT_N", "5": "SCL_L", "6": "SDA_L",
      "7": "SYS_ALERT_N", "8": "CHG_OTG", "9": "CHG_CE_N", "10": "CHG_ILIM", "11": "TS",
      "12": "QON_N", "13": "BAT", "14": "BAT", "15": "SYS", "16": "SYS", "17": "GND", "18": "GND",
      "19": "SW_CHG", "20": "SW_CHG", "21": "CHG_BTST", "22": "REGN", "23": "PMID", "25": "GND"},
     nc=["24"],
     mpn="BQ25895RTWR", mfr="Texas Instruments",
     desc="5A 1S buck charger, NVDC power path, I2C 0x6A. D+/D- shorted -> DCP (3.25A), real limit via ILIM pin")
C(sh, "C6", "1uF 25V", "VBUS", "GND", mpn="GRM188R61E105KA12D", desc="VBUS decoupling at IC")
C(sh, "C7", "10uF 25V", "PMID", "GND", fp=FP_C0805, mpn="GRM21BR61E106KA73L")
C(sh, "C8", "10uF 25V", "PMID", "GND", fp=FP_C0805, mpn="GRM21BR61E106KA73L")
C(sh, "C9", "47nF", "CHG_BTST", "SW_CHG", mpn="GRM188R71H473KA61D")
C(sh, "C10", "4.7uF 10V", "REGN", "GND", mpn="GRM188R61A475KE15D")
part(sh, "L1", SYM_L, "1.0uH", "UPS_RevB:IHLP2525CZ_6.86x6.47", {"1": "SW_CHG", "2": "SYS"},
     mpn="IHLP2525CZER1R0M01", mfr="Vishay", desc="1uH per BQ25895 datasheet (loop stability)")
C(sh, "C11", "10uF 10V", "SYS", "GND", fp=FP_C0805, mpn="GRM21BR61A106KE19L")
C(sh, "C12", "10uF 10V", "SYS", "GND", fp=FP_C0805, mpn="GRM21BR61A106KE19L")
C(sh, "C13", "100nF", "SYS", "GND", mpn="GRM188R71H104KA93D")
C(sh, "C14", "10uF 10V", "BAT", "GND", fp=FP_C0805, mpn="GRM21BR61A106KE19L")
C(sh, "C15", "100nF", "BAT", "GND", mpn="GRM188R71H104KA93D")
R(sh, "R5", "10k", "CHG_OTG", "GND", desc="OTG/boost mode disabled")
R(sh, "R6", "10k", "CHG_CE_N", "GND", desc="charging enabled")
# input-current limit selected from the USB-C Rp advertisement (MCU switches)
R(sh, "R7", "560", "CHG_ILIM", "GND", desc="base: 0.57-0.70A (USB default)")
R(sh, "R8", "523", "CHG_ILIM", "ILIM_SW1", desc="R7||R8 -> 1.18-1.47A")
R(sh, "R9", "178", "CHG_ILIM", "ILIM_SW2", desc="R7||R9 -> 2.35-2.92A")
part(sh, "Q2", SYM_NMOS_SW, "AO3400A", FP_SOT23, {"1": "ILIM_1A5", "2": "GND", "3": "ILIM_SW1"},
     mpn="AO3400A", mfr="Alpha & Omega", desc="ILIM 1.5A select")
part(sh, "Q3", SYM_NMOS_SW, "AO3400A", FP_SOT23, {"1": "ILIM_3A", "2": "GND", "3": "ILIM_SW2"},
     mpn="AO3400A", mfr="Alpha & Omega", desc="ILIM 3A select")
R(sh, "R10", "100k", "ILIM_1A5", "GND", desc="default off")
R(sh, "R11", "100k", "ILIM_3A", "GND", desc="default off")
# battery NTC (103AT) network
R(sh, "R12", "5.23k", "REGN", "TS", desc="RT1 (datasheet 5.21k)")
R(sh, "R13", "30.1k", "TS", "GND", desc="RT2 (datasheet 29.87k)")
part(sh, "JP1", SYM_JP3B12, "NTC_SEL", "Jumper:SolderJumper-3_P1.3mm_Bridged12_Pad1.0x1.5mm_NumberLabels",
     {"1": "BAT_NTC", "2": "TS_NTC", "3": "TS_FIX"},
     desc="1-2 (default) battery NTC, 2-3 fixed 10k (no thermal protection)")
R(sh, "R14", "0", "TS_NTC", "TS", desc="NTC path")
R(sh, "R15", "10k", "TS_FIX", "GND", desc="25C equivalent when no NTC")
# power button / ship-mode exit
part(sh, "SW1", SYM_SW, "PWR", "Button_Switch_SMD:SW_SPST_B3U-3000P", {"1": "QON_N", "2": "GND"},
     mpn="B3U-3000P", mfr="Omron", desc="Side-push power button at the board edge: wake/ship-mode exit (BQ /QON) + MCU")
part(sh, "Q4", SYM_NMOS_SMALL, "BSS138", FP_SOT23, {"1": "QON_N", "2": "GND", "3": "BTN_N"},
     mpn="BSS138", mfr="onsemi", desc="/QON level sense: BTN_N low = released, high = pressed")
R(sh, "R16", "1M", "3V3_AON", "BTN_N", desc="3.3uA idle")
# status LED
part(sh, "D4", SYM_LED, "ORANGE", FP_LED, {"1": "CHG_STAT_N", "2": "LED_CHG_A"},
     mpn="LTST-C191KFKT", mfr="Lite-On", desc="Charging LED (on = charging, 1Hz blink = fault)")
R(sh, "R17", "1.5k", "SYS", "LED_CHG_A")

# ==========================================================================
# Sheet 3: battery, fuse, fuel gauge
# ==========================================================================
sh = "battery"
part(sh, "J2", SYM_CONN2, "BATTERY 1S", "Connector_AMASS:AMASS_XT30UPB-M_1x02_P5.0mm_Vertical",
     {"1": "GND", "2": "BAT_CONN"}, mpn="XT30UPB-M", mfr="Amass",   # XT30: pad 1 is "-", pad 2 is "+"
     desc="1S Li-ion/LiPo, protected cell recommended, >=10A connector")
part(sh, "J3", SYM_CONN2, "NTC", "Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical",
     {"1": "BAT_NTC", "2": "GND"}, mpn="B2B-PH-K-S", mfr="JST", desc="Battery 10k NTC (103AT, B=3435)")
part(sh, "F1", SYM_FUSE, "10A fast", "Fuse:Fuse_2512_6332Metric", {"1": "BAT_CONN", "2": "BAT"},
     mpn="0451010.MRL", mfr="Littelfuse", desc="Battery fuse (NANO2 10A)")
part(sh, "U3", (LIB, "MAX17048G_T10"), "MAX17048G+T10", "Package_DFN_QFN:TDFN-8-1EP_2x2mm_P0.5mm_EP0.8x1.2mm",
     {"1": "GND", "2": "BAT", "3": "BAT", "4": "GND", "5": "SYS_ALERT_N", "6": "GND",
      "7": "SCL_L", "8": "SDA_L", "9": "GND"},
     mpn="MAX17048G+T10", mfr="Analog Devices", desc="ModelGauge fuel gauge, I2C 0x36")
C(sh, "C16", "100nF", "BAT", "GND", mpn="GRM188R71H104KA93D", desc="gauge VDD bypass")
R(sh, "R18", "470k", "BAT", "VBAT_SNS", desc="MCU battery divider (/2)")
R(sh, "R19", "470k", "VBAT_SNS", "GND")
C(sh, "C17", "100nF", "VBAT_SNS", "GND", mpn="GRM188R71H104KA93D", desc="ADC sampling reservoir")

# ==========================================================================
# Sheet 4: boost TPS61088 + eFuse TPS259470A
# ==========================================================================
sh = "boost"
part(sh, "U4", (LIB, "TPS61088RHLR"), "TPS61088RHLR", "UPS_RevB:TPS61088RHL_VQFN20",
     {"1": "BST_VCC", "2": "BOOST_EN", "3": "BST_FSW", "4": "BOOST_SW", "5": "BOOST_SW", "6": "BOOST_SW",
      "7": "BOOST_SW", "8": "BST_BOOT", "9": "SYS", "10": "BST_SS", "11": "GND", "12": "GND",
      "13": "BST_MODE", "14": "BOOST_OUT", "15": "BOOST_OUT", "16": "BOOST_OUT", "17": "BST_FB",
      "18": "BST_COMP", "19": "BST_ILIM", "20": "GND", "21": "GND"},
     mpn="TPS61088RHLR", mfr="Texas Instruments", desc="10A sync boost SYS -> 5.12V, 600kHz forced PWM")
part(sh, "L2", SYM_L, "1.2uH", "UPS_RevB:Coilcraft_XGL6030", {"1": "SYS", "2": "BOOST_SW"},
     mpn="XGL6030-122MEC", mfr="Coilcraft", desc="Isat > 10A")
C(sh, "C18", "22uF 10V", "SYS", "GND", fp=FP_C1206, mpn="GRM31CR61A226KE19L", desc="boost input")
C(sh, "C19", "22uF 10V", "SYS", "GND", fp=FP_C1206, mpn="GRM31CR61A226KE19L")
C(sh, "C20", "100nF", "SYS", "GND", mpn="GRM188R71H104KA93D")
C(sh, "C21", "4.7uF 10V", "BST_VCC", "GND", mpn="GRM188R61A475KE15D")
C(sh, "C22", "100nF", "BST_BOOT", "BOOST_SW", mpn="GRM188R71H104KA93D")
R(sh, "R20", "267k", "BST_FSW", "BOOST_SW", desc="fsw = 1/(Rf*23p/4 + 89n*Vout/Vin) = 600kHz")
C(sh, "C23", "47nF", "BST_SS", "GND", mpn="GRM188R71H473KA61D", desc="tss = 1.204V*47nF/5uA = 11ms")
R(sh, "R21", "0", "BST_MODE", "GND", desc="MODE=GND: forced PWM (DNP for PFM)")
R(sh, "R22", "120k", "BST_ILIM", "GND", desc="PWM: Ilim = 1.19e6/R - 1.6 = 8.3A (min 7.0A)")
R(sh, "R23", "182k", "BOOST_OUT", "BST_FB", desc="Vout = 1.204*(1+182/56) = 5.12V")
R(sh, "R24", "56k", "BST_FB", "GND")
R(sh, "R25", "33k", "BST_COMP", "BST_CZ", desc="Rc (loop verified in ngspice)")
C(sh, "C24", "3.3nF", "BST_CZ", "GND", mpn="GRM188R71H332KA01D", desc="Cc")
C(sh, "C25", "10pF", "BST_COMP", "GND", mpn="GRM1885C1H100JA01D", dnp=True, desc="Cp (DNP)")
for i, ref in enumerate(["C26", "C27", "C28", "C29"]):
    C(sh, ref, "22uF 10V", "BOOST_OUT", "GND", fp=FP_C1206, mpn="GRM31CR61A226KE19L", desc="boost output" if i == 0 else "")
C(sh, "C30", "1uF", "BOOST_OUT", "GND", mpn="GRM188R61E105KA12D")
C(sh, "C31", "100nF", "BOOST_OUT", "GND", mpn="GRM188R71H104KA93D")
R(sh, "R26", "1M", "BOOST_EN", "GND", desc="boost off unless MCU enables")
R(sh, "R27", "100k", "SYS", "BOOST_EN_JP", desc="MCU-less always-on option")
part(sh, "JP2", SYM_JP2, "ALWAYS_ON", "Jumper:SolderJumper-2_P1.3mm_Open_Pad1.0x1.5mm", {"1": "BOOST_EN_JP", "2": "BOOST_EN"},
     desc="close only if the MCU is not fitted")
part(sh, "U5", (LIB, "TPS259470ARPWR"), "TPS259470ARPWR", "UPS_RevB:TPS259470ARPW_VQFN10",
     {"1": "EF_UVLO", "2": "EF_OVLO", "4": "EFUSE_FLT_N", "5": "BOOST_OUT", "6": "5V_OUT",
      "7": "EF_DVDT", "8": "GND", "9": "EF_ILM", "10": "EF_ITIMER"},
     nc=["3"],
     mpn="TPS259470ARPWR", mfr="Texas Instruments",
     desc="eFuse: 3.67A limit, UVLO 4.52V, OVLO 5.70V, reverse-current blocking, auto-retry")
R(sh, "R28", "499k", "BOOST_OUT", "EF_UVLO")
R(sh, "R29", "37.4k", "EF_UVLO", "EF_OVLO")
R(sh, "R30", "143k", "EF_OVLO", "GND")
C(sh, "C32", "8.2nF", "EF_DVDT", "GND", mpn="GRM188R71H822KA01D", desc="SR = 2000/8200 = 0.24V/ms")
C(sh, "C33", "1.2nF", "EF_ITIMER", "GND", mpn="GRM188R71H122KA01D", desc="1ms overcurrent blanking")
R(sh, "R31", "909", "EF_ILM", "GND", desc="Ilim = 3334/909 = 3.67A; IMON 0.165V/A")
R(sh, "R32", "47k", "EF_ILM", "IOUT_SNS", desc="IMON to MCU ADC")
C(sh, "C34", "10nF", "IOUT_SNS", "GND", mpn="GRM188R71H103KA01D")
for ref in ["C35", "C36"]:
    C(sh, ref, "22uF 10V", "5V_OUT", "GND", fp=FP_C1206, mpn="GRM31CR61A226KE19L")
C(sh, "C37", "100nF", "5V_OUT", "GND", mpn="GRM188R71H104KA93D")
part(sh, "D5", SYM_LED, "GREEN", FP_LED, {"1": "GND", "2": "LED_PWR_A"},
     mpn="LTST-C191KGKT", mfr="Lite-On", desc="5V output ON")
R(sh, "R33", "2.2k", "5V_OUT", "LED_PWR_A")

# ==========================================================================
# Sheet 5: MCU, RTC, LDO, I2C isolation
# ==========================================================================
sh = "mcu"
part(sh, "U6", SYM_LDO, "MCP1700T-3302E/TT", "Package_TO_SOT_SMD:SOT-23",
     {"1": "GND", "2": "3V3_AON", "3": "SYS"}, mpn="MCP1700T-3302E/TT", mfr="Microchip",
     desc="Always-on 3.3V, 1.6uA Iq")
C(sh, "C38", "1uF", "SYS", "GND", mpn="GRM188R61E105KA12D")
C(sh, "C39", "1uF", "3V3_AON", "GND", mpn="GRM188R61E105KA12D")
part(sh, "U7", SYM_MCU, "ATtiny1617-MNR", "Package_DFN_QFN:QFN-24-1EP_4x4mm_P0.5mm_EP2.6x2.6mm",
     {"4": "3V3_AON", "3": "GND", "25": "GND",
      "23": "UPDI", "24": "VBAT_SNS", "1": "VBUS_SNS", "2": "IOUT_SNS",
      "5": "LED_B1", "6": "LED_B2", "7": "LED_B3", "8": "LED_B4",
      "16": "SCL_L", "15": "SDA_L", "14": "BOOST_EN", "13": "BTN_N", "12": "ILIM_1A5", "11": "ILIM_3A",
      "10": "RP_1A5_N", "9": "RP_3A_N",
      "17": "MCU_SHDN_REQ", "18": "MCU_PI_ALIVE", "19": "RTC_INT_N", "20": "EFUSE_FLT_N",
      "21": "MCU_HOST_INT", "22": "SYS_ALERT_N"},
     mpn="ATTINY1617-MNR", mfr="Microchip", desc="UPS supervisor, I2C client 0x57 / host when Pi is off")
C(sh, "C40", "100nF", "3V3_AON", "GND", mpn="GRM188R71H104KA93D")
C(sh, "C41", "1uF", "3V3_AON", "GND", mpn="GRM188R61E105KA12D")
R(sh, "R34", "100k", "VBUS_RAW", "VBUS_SNS", desc="VBUS divider 0.213")
R(sh, "R35", "27k", "VBUS_SNS", "GND")
C(sh, "C42", "10nF", "VBUS_SNS", "GND", mpn="GRM188R71H103KA01D")
for i in range(4):
    part(sh, "D%d" % (6 + i), SYM_LED, "BLUE", FP_LED, {"1": "GND", "2": "LED_B%d_A" % (i + 1)},
         mpn="LTST-C191TBKT", mfr="Lite-On", desc="Battery level %d/4" % (i + 1))
    R(sh, "R%d" % (36 + i), "1k", "LED_B%d" % (i + 1), "LED_B%d_A" % (i + 1))
part(sh, "J4", SYM_CONN3, "UPDI", "Connector_PinHeader_1.27mm:PinHeader_1x03_P1.27mm_Vertical",
     {"1": "UPDI", "2": "3V3_AON", "3": "GND"}, desc="UPDI programming (pads, header not fitted)", dnp=True)
R(sh, "R40", "100k", "3V3_AON", "SYS_ALERT_N", desc="open-drain alert pull-up")
R(sh, "R41", "100k", "3V3_AON", "EFUSE_FLT_N")
R(sh, "R42", "100k", "3V3_AON", "RTC_INT_N")
# RTC
part(sh, "U8", SYM_RTC, "PCF85063ATL", "Package_DFN_QFN:DFN-10-1EP_2.6x2.6mm_P0.5mm_EP1.3x2.2mm",
     {"1": "RTC_OSCI", "2": "RTC_OSCO", "3": "GND", "4": "RTC_INT_N", "5": "GND", "6": "SDA_L",
      "7": "SCL_L", "10": "3V3_AON"},
     nc=["8", "9"], mpn="PCF85063ATL/1,118", mfr="NXP", desc="RTC with alarm wake, I2C 0x51, CLKOUT off")
part(sh, "Y1", SYM_XTAL, "32.768kHz 12.5pF", "Crystal:Crystal_SMD_3215-2Pin_3.2x1.5mm",
     {"1": "RTC_OSCI", "2": "RTC_OSCO"}, mpn="FC-135 32.7680KA-A3", mfr="Epson")
C(sh, "C43", "100nF", "3V3_AON", "GND", mpn="GRM188R71H104KA93D")
# local I2C bus pull-ups (always-on side)
R(sh, "R43", "2.2k", "3V3_AON", "SDA_L")
R(sh, "R44", "2.2k", "3V3_AON", "SCL_L")
# I2C isolation to the Pi (off when Pi 3V3 is absent)
part(sh, "Q5", SYM_NMOS_SMALL, "BSS138", FP_SOT23, {"1": "HOST_3V3", "2": "PI_SDA", "3": "SDA_L"},
     mpn="BSS138", mfr="onsemi", desc="I2C SDA isolator / level shifter")
part(sh, "Q6", SYM_NMOS_SMALL, "BSS138", FP_SOT23, {"1": "HOST_3V3", "2": "PI_SCL", "3": "SCL_L"},
     mpn="BSS138", mfr="onsemi", desc="I2C SCL isolator / level shifter")
R(sh, "R45", "3.3k", "HOST_3V3", "PI_SDA")
R(sh, "R46", "3.3k", "HOST_3V3", "PI_SCL")
# Pi control signals
R(sh, "R47", "1k", "MCU_SHDN_REQ", "PI_SHDN_REQ", desc="MCU -> Pi: shutdown request")
R(sh, "R48", "1k", "PI_ALIVE", "MCU_PI_ALIVE", desc="Pi -> MCU: OS running")
R(sh, "R49", "100k", "MCU_PI_ALIVE", "GND", desc="low when Pi is off")
R(sh, "R50", "1k", "MCU_HOST_INT", "PI_UPS_INT_N", desc="MCU -> Pi interrupt (open drain)")
R(sh, "R51", "10k", "HOST_3V3", "PI_UPS_INT_N")

# ==========================================================================
# Sheet 6: header, aux connectors, test points, mechanics
# ==========================================================================
sh = "header"
hdr = {str(n): None for n in range(1, 41)}
hdr.update({"1": "HOST_3V3", "17": "HOST_3V3", "2": "5V_OUT", "4": "5V_OUT",
            "3": "PI_SDA", "5": "PI_SCL", "7": "PI_UPS_INT_N", "11": "PI_SHDN_REQ", "13": "PI_ALIVE"})
for g in (6, 9, 14, 20, 25, 30, 34, 39):
    hdr[str(g)] = "GND"
part(sh, "J5", SYM_HDR40, "OrangePi Zero 3W", "Connector_PinSocket_2.54mm:PinSocket_2x20_P2.54mm_Vertical",
     {k: v for k, v in hdr.items() if v}, nc=[k for k, v in hdr.items() if not v],
     mpn="2x20 female socket 2.54mm, 8.5mm (e.g. Samtec SSW-120-01-T-D)",
     desc="female socket on the BOTTOM side: the UPS sits on top of the Pi (HAT); pin positions identical to the Pi's header seen from above")
C(sh, "C44", "100nF", "HOST_3V3", "GND", mpn="GRM188R71H104KA93D")
part(sh, "J6", SYM_CONN2, "AUX 5V", "Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical",
     {"1": "5V_OUT", "2": "GND"}, mpn="B2B-PH-K-S", mfr="JST", desc="Aux 5V out (fan etc., shares eFuse limit)")
for ref, net in [("TP1", "VBUS"), ("TP2", "SYS"), ("TP3", "BAT"), ("TP4", "BOOST_OUT"),
                 ("TP5", "5V_OUT"), ("TP6", "3V3_AON"), ("TP7", "GND"), ("TP8", "GND")]:
    part(sh, ref, SYM_TP, net, FP_TP, {"1": net}, desc="test point")
for i in range(1, 5):
    part(sh, "H%d" % i, SYM_MH, "M2.5", "MountingHole:MountingHole_2.7mm_M2.5", {}, desc="Pi mounting hole")

# power flags (ERC: nets fed only by connectors/passives)
FLAGS = ["GND", "VBUS_RAW", "VBUS", "BAT", "HOST_3V3"]

# --------------------------------------------------------------------------
def nets():
    out = {}
    for p in PARTS:
        for pin, n in p["pins"].items():
            out.setdefault(n, []).append((p["ref"], pin))
    return out

if __name__ == "__main__":
    ns = nets()
    print(len(PARTS), "parts,", len(ns), "nets")
    for n, l in sorted(ns.items()):
        if len(l) < 2:
            print("SINGLE-PIN NET", n, l)
