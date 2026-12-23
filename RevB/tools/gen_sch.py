"""Generate the Rev B hierarchical KiCad 9 schematic from design.py."""
import re
import copy, math, os, sys, uuid, json, datetime
from sexp import parse, dump, find, findall, Sym
import libs
import design as D

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REVA_SCH = os.path.join(ROOT, "..", "OrangePi_Zero3W_UPS_RevA.kicad_sch")
LIBDIR = os.path.join(ROOT, "lib")
PROJ = D.PROJECT
NS = uuid.UUID("6b1f3c2e-0d3c-4b4e-9a35-2f7a5c0e9b11")
DATE = "2026-12-11"

def U(*k):
    """deterministic uuid so regenerating keeps stable ids"""
    return str(uuid.uuid5(NS, "/".join(str(x) for x in k)))

S = Sym
def font(hide=False, justify=None, size=1.27):
    e = [S("effects"), [S("font"), [S("size"), size, size]]]
    if justify:
        e.append([S("justify")] + [S(j) for j in justify.split()])
    if hide:
        e.append([S("hide"), S("yes")])
    return e

# --------------------------------------------------------------------------
# custom library from the (already corrected) Rev A embedded symbols
# --------------------------------------------------------------------------
CUSTOM_MAP = {"BQ25895RTWR:BQ25895RTWR": "BQ25895RTWR", "STUSB4500LQTR:STUSB4500LQTR": "STUSB4500LQTR",
              "TPS61088RHLR:TPS61088RHLR": "TPS61088RHLR", "TPS25947_fixed:TPS259470ARPWR": "TPS259470ARPWR",
              "MAX17048G_T10:MAX17048G_T10": "MAX17048G_T10", "STL9P3LLH6:STL9P3LLH6": "STL9P3LLH6",
              "ESDA25P35-1U1M:ESDA25P35-1U1M": "ESDA25P35-1U1M", "ESDA7P120-1U1M:ESDA7P120-1U1M": "ESDA7P120-1U1M"}
DATASHEETS = {"BQ25895RTWR": "https://www.ti.com/lit/ds/symlink/bq25895.pdf",
              "STUSB4500LQTR": "https://www.st.com/resource/en/datasheet/stusb4500l.pdf",
              "TPS61088RHLR": "https://www.ti.com/lit/gpn/tps61088",
              "TPS259470ARPWR": "https://www.ti.com/lit/ds/symlink/tps25947.pdf",
              "MAX17048G_T10": "https://www.analog.com/media/en/technical-documentation/data-sheets/MAX17048-MAX17049.pdf",
              "STL9P3LLH6": "https://www.st.com/resource/en/datasheet/stl9p3llh6.pdf",
              "ESDA25P35-1U1M": "https://www.st.com/resource/en/datasheet/esda25p35-1u1m.pdf",
              "ESDA7P120-1U1M": "https://www.st.com/resource/en/datasheet/esda7p120-1u1m.pdf"}

def build_custom_lib():
    sch = parse(open(REVA_SCH, encoding="utf8").read())
    out = {}
    for s in findall(find(sch, "lib_symbols"), "symbol"):
        if s[1] not in CUSTOM_MAP:
            continue
        name = CUSTOM_MAP[s[1]]
        s = copy.deepcopy(s)
        s[1] = name
        for sub in findall(s, "symbol"):
            for p in findall(sub, "pin"):
                nm = find(p, "name")
                if nm[1].startswith("D") and nm[1] not in ("D+", "DSEL", "DVDT", "DISCH") and len(nm[1]) == 2:
                    nm[1] = "D-"
                if name == "MAX17048G_T10" and nm[1] == "~{ALERT}":
                    p[1] = S("open_collector")   # ALRT is open-drain
        for p in findall(s, "property"):
            if p[1] == "Datasheet":
                p[2] = DATASHEETS.get(name, "")
            if p[1] == "Footprint":
                p[2] = ""
        out[name] = s
    lib = [S("kicad_symbol_lib"), [S("version"), 20241209], [S("generator"), "ups_revb_gen"],
           [S("generator_version"), "9.0"]] + [out[k] for k in sorted(out)]
    os.makedirs(LIBDIR, exist_ok=True)
    open(os.path.join(LIBDIR, "UPS_RevB.kicad_sym"), "w", encoding="utf8").write(dump(lib) + "\n")
    return os.path.join(LIBDIR, "UPS_RevB.kicad_sym")

CUSTOM_LIB = None

def get_sym(libnick, name):
    if libnick == D.LIB:
        return libs.get_symbol(CUSTOM_LIB, name)
    return libs.std(libnick, name)

# --------------------------------------------------------------------------
# geometry
# --------------------------------------------------------------------------
def rot(x, y, r):
    a = math.radians(r)
    return (x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a))

def snap(v, g=1.27):
    return round(round(v / g) * g, 4)

def pin_geom(sym, rotation):
    """pins in sheet-relative coordinates (y down) with outward unit direction"""
    res = []
    for p in libs.pins(sym):
        if p["unit"] not in (0, 1):
            continue
        x, y = rot(p["x"], p["y"], rotation)
        out_ang = (p["angle"] + 180 + rotation) % 360
        dx, dy = round(math.cos(math.radians(out_ang))), -round(math.sin(math.radians(out_ang)))
        res.append(dict(p, rx=round(x, 4), ry=round(-y, 4), dx=dx, dy=dy))
    return res

TWO_PIN_ROT = {("Device", "R"): 90, ("Device", "C"): 90, ("Device", "L"): 90, ("Device", "Fuse"): 90}
STUB = 2.54

def text_w(s):
    return 1.27 * 0.95 * len(s) + 3.0

# --------------------------------------------------------------------------
class Sheet:
    def __init__(self, key, title, page, root_uuid, global_nets):
        self.key, self.title, self.page = key, title, page
        self.uuid = U("sheet", key)
        self.root_uuid = root_uuid
        self.path = "/%s/%s" % (root_uuid, self.uuid)
        self.items = []
        self.libsyms = {}
        self.global_nets = global_nets
        self.pwr_n = 0

    def add_libsym(self, lib_id, sym):
        if lib_id not in self.libsyms:
            s = copy.deepcopy(sym)
            s[1] = lib_id
            self.libsyms[lib_id] = s

    def wire(self, x1, y1, x2, y2):
        self.items.append([S("wire"), [S("pts"), [S("xy"), x1, y1], [S("xy"), x2, y2]],
                           [S("stroke"), [S("width"), 0], [S("type"), S("default")]],
                           [S("uuid"), U(self.key, "w", x1, y1, x2, y2)]])

    def label(self, net, x, y, dx, dy):
        ang = {(1, 0): 0, (-1, 0): 180, (0, -1): 90, (0, 1): 270}[(dx, dy)]
        just = "left" if ang in (0, 90) else "right"
        if net in self.global_nets:
            self.items.append([S("global_label"), net, [S("shape"), S("passive")], [S("at"), x, y, ang],
                               [S("fields_autoplaced"), S("yes")], font(justify=just),
                               [S("uuid"), U(self.key, "gl", net, x, y)],
                               [S("property"), "Intersheetrefs", "${INTERSHEET_REFS}", [S("at"), x, y, 0], font(hide=True)]])
        else:
            self.items.append([S("label"), net, [S("at"), x, y, ang], [S("fields_autoplaced"), S("yes")],
                               font(justify=just + " bottom"), [S("uuid"), U(self.key, "l", net, x, y)]])

    def noconnect(self, x, y):
        self.items.append([S("no_connect"), [S("at"), x, y], [S("uuid"), U(self.key, "nc", x, y)]])

    def text(self, s, x, y, size=1.27):
        self.items.append([S("text"), s, [S("exclude_from_sim"), S("no")], [S("at"), x, y, 0],
                           font(justify="left top", size=size), [S("uuid"), U(self.key, "t", x, y)]])

    def symbol(self, lib_id, sym, ref, value, x, y, r, fp="", extra_props=None, dnp=False, in_bom=True, on_board=True, hide_val=False):
        self.add_libsym(lib_id, sym)
        props = []
        libprops = {p[1]: p for p in findall(sym, "property")}
        for name in ("Reference", "Value", "Footprint", "Datasheet", "Description"):
            lp = libprops.get(name)
            val = {"Reference": ref, "Value": value, "Footprint": fp}.get(name, lp[2] if lp else "")
            if lp is not None:
                at = find(lp, "at")
                px, py = rot(float(at[1]), float(at[2]), r)
                pa = (float(at[3]) if len(at) > 3 else 0) % 180
                pa = (pa + r) % 180
            else:
                px, py, pa = 0, 0, 0
            hide = name not in ("Reference", "Value") or (name == "Value" and hide_val)
            if lp is not None and find(lp, "effects") is not None and any(
                    isinstance(z, list) and z and z[0] == "hide" for z in find(lp, "effects")):
                hide = True
            if ref.startswith("#"):
                hide = name != "Value" or hide_val
            fx, fy = snap(x + px, 0.01), snap(y - py, 0.01)
            just = None
            if self._fieldpos and name in self._fieldpos:
                fx, fy, pa = self._fieldpos[name]
                just = None
            props.append([S("property"), name, val, [S("at"), fx, fy, pa], font(hide=hide, justify=just)])
        for k, v in (extra_props or {}).items():
            props.append([S("property"), k, v, [S("at"), x, y, 0], font(hide=True)])
        pins = [[S("pin"), p["number"], [S("uuid"), U(self.key, ref, "pin", p["number"])]]
                for p in libs.pins(sym) if p["unit"] in (0, 1)]
        e = [S("symbol"), [S("lib_id"), lib_id], [S("at"), x, y, r], [S("unit"), 1],
             [S("exclude_from_sim"), S("no")], [S("in_bom"), S("yes" if in_bom else "no")],
             [S("on_board"), S("yes" if on_board else "no")], [S("dnp"), S("yes" if dnp else "no")],
             [S("uuid"), U(self.key, "sym", ref)]] + props + pins + \
            [[S("instances"), [S("project"), PROJ, [S("path"), self.path, [S("reference"), ref], [S("unit"), 1]]]]]
        self.items.append(e)

    def gnd(self, x, y, dx, dy):
        self.pwr_n += 1
        ref = "#PWR%s%02d" % (self.page, self.pwr_n)
        sym = libs.std("power", "GND")
        r = {(0, 1): 0, (0, -1): 180, (1, 0): 90, (-1, 0): 270}[(dx, dy)]
        self.symbol("power:GND", sym, ref, "GND", x, y, r, in_bom=False, on_board=False)

    def pwr_flag(self, x, y):
        self.pwr_n += 1
        ref = "#FLG%s%02d" % (self.page, self.pwr_n)
        self.symbol("power:PWR_FLAG", libs.std("power", "PWR_FLAG"), ref, "PWR_FLAG", x, y, 0, in_bom=False, on_board=False)

    _fieldpos = None

    def place_part(self, p, x, y, r, sym, geo):
        if p["sym"] in TWO_PIN_ROT or p["sym"] in (("Device", "LED"), ("Device", "Crystal"), ("Jumper", "SolderJumper_2_Open")):
            fa = 90 if r == 90 else 0
            self._fieldpos = {"Reference": (x, y - 2.54, fa), "Value": (x, y + 2.54, fa)}
        else:
            self._fieldpos = None
        libnick, name = p["sym"]
        lib_id = "%s:%s" % (libnick, name)
        extra = {}
        if p["mpn"]:
            extra["MPN"] = p["mpn"]
        if p["mfr"]:
            extra["Manufacturer"] = p["mfr"]
        if p["desc"]:
            extra["Notes"] = p["desc"]
        self.symbol(lib_id, sym, p["ref"], p["value"], x, y, r, fp=p["fp"], extra_props=extra, dnp=p["dnp"],
                    in_bom=not re.match(r"(H|TP|JP)\d", p["ref"]))
        self._fieldpos = None
        done = set()
        for g in geo:
            num = g["number"]
            ax, ay = snap(x + g["rx"]), snap(y + g["ry"])
            key = (ax, ay)
            if num in p["pins"]:
                net = p["pins"][num]
                if key in done:
                    continue
                done.add(key)
                ex, ey = snap(ax + g["dx"] * STUB), snap(ay + g["dy"] * STUB)
                self.wire(ax, ay, ex, ey)
                if net == "GND":
                    self.gnd(ex, ey, g["dx"], g["dy"])
                else:
                    self.label(net, ex, ey, g["dx"], g["dy"])
            elif num in p["nc"]:
                if key not in done:
                    self.noconnect(ax, ay)
                    done.add(key)
            elif g["type"] == "no_connect" or g["hidden"]:
                pass
            else:
                raise SystemExit("pin %s.%s (%s) not assigned" % (p["ref"], num, g["name"]))

    def write(self, fname, paper, extra_root=None):
        tb = [S("title_block"), [S("title"), "OrangePi Zero 3W UPS - " + self.title], [S("date"), DATE],
              [S("rev"), "B"], [S("company"), "ups-orangepizero3w"],
              [S("comment"), 1, "Generated from tools/design.py - edit the design file, then re-run tools/gen_sch.py"]]
        e = [S("kicad_sch"), [S("version"), 20250114], [S("generator"), "eeschema"],
             [S("generator_version"), "9.0"], [S("uuid"), self.uuid if extra_root is None else self.root_uuid],
             [S("paper"), paper], tb,
             [S("lib_symbols")] + [self.libsyms[k] for k in sorted(self.libsyms)]] + self.items
        if extra_root is not None:
            e += extra_root
        e.append([S("embedded_fonts"), S("no")])
        open(fname, "w", encoding="utf8").write(dump(e) + "\n")

# --------------------------------------------------------------------------
PAPERS = [("A3", 420, 297), ("A2", 594, 420), ("A1", 841, 594)]

def layout_sheet(sh, parts):
    """row packer: parts in design order, each with a bbox that includes stubs+labels"""
    boxes = []
    for p in parts:
        libnick, name = p["sym"]
        sym = get_sym(libnick, name)
        r = TWO_PIN_ROT.get(p["sym"], 0)
        geo = pin_geom(sym, r)
        xs, ys = [0.0], [0.0]
        for g in geo:
            if g["number"] not in p["pins"] and g["number"] not in p["nc"]:
                continue
            net = p["pins"].get(g["number"], "")
            L = STUB + (text_w(net) if net and net != "GND" else (5 if net == "GND" else 0))
            xs += [g["rx"], g["rx"] + g["dx"] * L]
            ys += [g["ry"], g["ry"] + g["dy"] * L]
        body = 6.0 if len(geo) <= 3 else 4.0
        x0, x1 = min(xs) - body, max(xs) + body
        y0, y1 = min(ys) - 6.35, max(ys) + 6.35
        boxes.append((p, sym, r, geo, x0, y0, x1, y1))
    for paper, W, H in PAPERS:
        left, top, right, bottom = 15.24, 25.4, W - 15.24, H - 45
        cx, cy, rowh, placed, ok = left, top, 0, [], True
        for (p, sym, r, geo, x0, y0, x1, y1) in boxes:
            w, h = x1 - x0, y1 - y0
            if cx + w > right and cx > left:
                cx, cy, rowh = left, cy + rowh + 2.54, 0
            if cy + h > bottom:
                ok = False
                break
            placed.append((p, sym, r, geo, snap(cx - x0, 2.54), snap(cy - y0, 2.54)))
            cx += w + 5.08
            rowh = max(rowh, h)
        if ok:
            break
    for (p, sym, r, geo, x, y) in placed:
        sh.place_part(p, x, y, r, sym, geo)
    return paper, W, H, cy + rowh

NOTES = {
    "input": "USB-C 5V sink (STUSB4500L, no PD). D+/D- of the receptacle are not used.\n"
             "STUSB4500L enables the P-MOSFET Q1 only after a valid Type-C source is attached\n"
             "(short-to-VBUS protected CC, dead-battery mode). RP_3A/RP_1A5 tell the MCU the\n"
             "advertised source current so the charger input limit can follow it.",
    "charger": "BQ25895: NVDC power path, SYS min 3.5V, default VREG 4.208V / ICHG 2.048A (MCU and Pi can override).\n"
               "D+/D- tied together -> DCP detected -> IINLIM 3.25A; the effective limit is set by the ILIM pin:\n"
               "  R7 only: 0.57-0.70A (USB default)   R7||R8 (Q2 on): 1.18-1.47A   R7||R9 (Q3 on): 2.35-2.92A  (KILIM 320-390, Monte Carlo)\n"
               "L1 = 1.0uH as required by the datasheet for loop stability (Rev A used 2.2uH).\n"
               "SW1: press = MCU power button; long press 12-18s without USB = BQ full system reset; exits ship mode.",
    "battery": "Battery: 1S Li-ion/LiPo on XT30 (>10A). Battery current reaches ~6A at 3.0V / 3A load,\n"
               "so the Rev A JST-PH (2A) battery connector was replaced. NTC on separate JST-PH.\n"
               "F1 protects wiring against a shorted pack/board. A protected cell is still recommended.",
    "boost": "TPS61088 boost SYS -> 5.12V, 600kHz forced PWM, peak switch limit 8.3A typ (7.0A min).\n"
             "TPS259470A eFuse: UVLO 4.52V / OVLO 5.70V, 3.67A active current limit, 21ms soft start,\n"
             "true reverse-current blocking (the Pi may also be powered from its own USB-C).\n"
             "MCU controls BOOST_EN; when the boost is off its output falls to VIN-Vdiode < UVLO, so the Pi is off.",
    "mcu": "ATtiny1617 supervisor on always-on 3.3V (MCP1700). I2C: host on the local bus only while 5V is OFF\n"
           "(Pi unpowered), client at 0x57 while the Pi runs. Q5/Q6 isolate the Pi's I2C when the Pi is off.\n"
           "Local bus: BQ25895 0x6A, MAX17048 0x36, STUSB4500L 0x28, PCF85063A 0x51, MCU 0x57.",
    "header": "J5 pads use the Pi's own header geometry (top view). Fit a 2x20 female socket on the top side;\n"
              "the Orange Pi Zero 3W stacks on top with its header pins pointing down.\n"
              "Pi GPIO: pin 7 = UPS_INT_N (in), pin 11 = SHDN_REQ (in, high = please shut down), pin 13 = PI_ALIVE (out).",
}

def main():
    global CUSTOM_LIB
    CUSTOM_LIB = build_custom_lib()
    root_uuid = U("root")
    nets_sheets = {}
    for p in D.PARTS:
        for n in p["pins"].values():
            nets_sheets.setdefault(n, set()).add(p["sheet"])
    for n in D.FLAGS:
        nets_sheets.setdefault(n, set()).add("header")
    global_nets = {n for n, s in nets_sheets.items() if len(s) > 1}
    sheet_objs = []
    for i, (key, title) in enumerate(D.SHEETS):
        sh = Sheet(key, title, i + 2, root_uuid, global_nets)
        parts = [p for p in D.PARTS if p["sheet"] == key]
        paper, W, H, used = layout_sheet(sh, parts)
        y = H - 40
        if key == "header":
            # power flags along the bottom
            x = 20.32
            for net in D.FLAGS:
                fx, fy = snap(x, 2.54), snap(y - 12.7, 2.54)
                sh.pwr_flag(fx, fy)
                sh.wire(fx, fy, fx, fy + 2.54)
                if net == "GND":
                    sh.gnd(fx, fy + 2.54, 0, 1)
                else:
                    sh.label(net, fx, fy + 2.54, 0, 1)
                x += 25.4
        sh.text(NOTES.get(key, ""), 20.32, snap(y + 2.54, 2.54))
        sh.write(os.path.join(ROOT, key + ".kicad_sch"), paper)
        sheet_objs.append((sh, paper))
    # root
    root = Sheet("root", "Top level", 1, root_uuid, global_nets)
    items = []
    for i, (sh, paper) in enumerate(sheet_objs):
        col, row = i % 3, i // 3
        x, y = 30.48 + col * 127, 50.8 + row * 76.2
        w, h = 101.6, 50.8
        items.append([S("sheet"), [S("at"), x, y], [S("size"), w, h], [S("exclude_from_sim"), S("no")],
                      [S("in_bom"), S("yes")], [S("on_board"), S("yes")], [S("dnp"), S("no")],
                      [S("fields_autoplaced"), S("yes")],
                      [S("stroke"), [S("width"), 0.1524], [S("type"), S("solid")]],
                      [S("fill"), [S("color"), 0, 0, 0, 0.0]],
                      [S("uuid"), sh.uuid],
                      [S("property"), "Sheetname", sh.title, [S("at"), x, y - 0.7116, 0], font(justify="left bottom")],
                      [S("property"), "Sheetfile", sh.key + ".kicad_sch", [S("at"), x, y + h + 0.5884, 0], font(justify="left top")],
                      [S("instances"), [S("project"), PROJ, [S("path"), "/" + root_uuid, [S("page"), str(sh.page)]]]]])
    root.items = items
    root.text("OrangePi Zero 3W UPS - Rev B\n\n"
              "Power: USB-C 5V/3A -> STUSB4500L + PMOS -> BQ25895 (NVDC, 1S charger) -> SYS -> TPS61088 boost 5.12V\n"
              "       -> TPS259470A eFuse -> Orange Pi 5V (header pins 2/4) + aux JST.  Online topology: no switchover gap.\n"
              "Supervisor: ATtiny1617 (button, LEDs, auto power-on, safe shutdown handshake, watchdog, RTC wake).\n"
              "Monitoring: MAX17048 fuel gauge, BQ25895 ADC, eFuse IMON, RTC PCF85063A - all reachable from the Pi over I2C.",
              30.48, 210, size=1.778)
    root.write(os.path.join(ROOT, PROJ + ".kicad_sch"), "A3",
               extra_root=items and [[S("sheet_instances"), [S("path"), "/", [S("page"), "1"]]]])
    # fix: root items were written through extra_root? (sheet blocks are in items)
    write_project_files()
    print("schematic written:", [s.key for s, _ in sheet_objs])

def write_project_files():
    open(os.path.join(ROOT, "sym-lib-table"), "w").write(
        '(sym_lib_table\n  (version 7)\n  (lib (name "UPS_RevB")(type "KiCad")(uri "${KIPRJMOD}/lib/UPS_RevB.kicad_sym")(options "")(descr "Rev B custom ICs"))\n)\n')
    open(os.path.join(ROOT, "fp-lib-table"), "w").write(
        '(fp_lib_table\n  (version 7)\n  (lib (name "UPS_RevB")(type "KiCad")(uri "${KIPRJMOD}/lib/UPS_RevB.pretty")(options "")(descr "Rev B custom footprints"))\n)\n')
    pro = os.path.join(ROOT, PROJ + ".kicad_pro")
    if not os.path.exists(pro):
        json.dump({"meta": {"filename": PROJ + ".kicad_pro", "version": 3},
                   "schematic": {"legacy_lib_dir": "", "legacy_lib_list": []},
                   "sheets": [[U("root"), "Root"]] + [[U("sheet", k), t] for k, t in D.SHEETS],
                   "text_variables": {}}, open(pro, "w"), indent=2)

if __name__ == "__main__":
    main()
