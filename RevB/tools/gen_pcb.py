"""
Rev B PCB generator (run with KiCad's python):
    "C:/Program Files/KiCad/9.0/bin/python.exe" tools/gen_pcb.py

 * reads build/netlist.net (kicad-cli sch export netlist) -> footprints linked to
   the schematic symbols by UUID path (so "Update PCB from Schematic" and the DRC
   schematic-parity check work),
 * 65 x 32 mm 4-layer board, Orange Pi Zero 3W / RPi-Zero hole pattern and header
   position identical to Rev A,
 * hand placement of every power-stage part (power flows right -> left:
   USB-C -> PMOS -> BQ25895 -> SYS -> TPS61088 -> eFuse -> header 5V pins),
 * small parts are placed by a nearest-free-spot search next to the IC pin they
   serve (decoupling caps first),
 * writes OPI3W_UPS_RevB.kicad_pcb (unrouted; tools/route_pcb.py routes it).
"""
import os, re, sys, math, json
import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
PRJ = os.path.dirname(HERE)
KIFP = r"C:/Program Files/KiCad/9.0/share/kicad/footprints"
PCB = os.path.join(PRJ, "OPI3W_UPS_RevB.kicad_pcb")
OX, OY = 100.0, 100.0           # board origin on the canvas (mm)
W, H = 65.0, 32.0

def mm(v): return pcbnew.FromMM(v)
def V(x, y): return pcbnew.VECTOR2I(mm(OX + x), mm(OY + y))

# ------------------------------------------------------------------ netlist
def read_netlist():
    txt = open(os.path.join(PRJ, "build", "netlist.net"), encoding="utf8").read()
    comp_txt = txt[txt.index("(components"):txt.index("(libparts")]
    comps = {}
    for chunk in comp_txt.split('(comp (ref "')[1:]:
        ref = chunk[:chunk.index('"')]
        g = lambda pat: (re.search(pat, chunk, re.S) or [None, ""])[1]
        sp = re.search(r'\(sheetpath \(names "([^"]*)"\) \(tstamps "([^"]*)"\)\)', chunk)
        props = {k: v for k, v in re.findall(r'\(property \(name "([^"]+)"\) \(value "([^"]*)"\)\)', chunk)}
        comps[ref] = dict(value=g(r'\(value "([^"]*)"\)'), fp=g(r'\(footprint "([^"]*)"\)'),
                          sheet_names=sp.group(1), sheet_ts=sp.group(2),
                          ts=re.search(r'\n\s*\(tstamps "([^"]*)"\)\)', chunk).group(1),
                          dnp='(property (name "dnp"))' in chunk, props=props)
    nets = {}
    net_txt = txt[txt.index("(nets"):]
    for m in re.finditer(r'\(net \(code "\d+"\) \(name "([^"]*)"\)(.*?)(?=\n    \(net |\Z)', net_txt, re.S):
        for r, p in re.findall(r'\(node \(ref "([^"]+)"\) \(pin "([^"]+)"\)', m.group(2)):
            nets.setdefault(m.group(1), []).append((r, p))
    return comps, nets

def short(n): return n.split("/")[-1]

# ------------------------------------------------------------------ placement plan
# (x, y, rot, side)  side: F/B ; coordinates relative to the board's top-left corner
FIXED = {
    "J5": (8.38, 5.60, 270, "B"),                     # 40-pin female socket on the bottom, pin 1 inner row (Rev A position)
    "H1": (3.49, 4.53, 0, "F"), "H2": (61.52, 4.53, 0, "F"),
    "H3": (3.49, 27.50, 0, "F"), "H4": (61.52, 27.50, 0, "F"),
    # input
    "J1": (60.70, 16.0, 90, "F"),                    # USB-C opening on the right edge
    "D3": (55.2, 12.6, 90, "F"), "D1": (55.2, 18.4, 90, "F"), "D2": (55.2, 21.2, 90, "F"),
    "Q1": (51.6, 10.9, 180, "F"),
    "U1": (53.0, 26.0, 180, "F"),
    # charger
    "U2": (45.4, 13.6, 180, "F"),
    "L1": (37.5, 16.4, 180, "F"),
    "C14": (41.0, 9.7, 180, "F"), "C15": (41.3, 11.9, 180, "F"),   # BAT caps beside U2.13/14
    "C13": (38.5, 11.3, 90, "F"),                   # SYS cap on the U2 -> L2 strip
    "C9": (44.1, 17.8, 90, "F"), "C10": (45.65, 17.8, 270, "F"),   # BTST, REGN at their pins
    "C7": (47.4, 18.0, 270, "F"), "C8": (49.45, 18.0, 270, "F"),   # PMID
    "C6": (49.6, 15.1, 0, "F"),                      # VBUS
    # battery
    "F1": (45.4, 22.0, 180, "F"),
    "J2": (41.8, 28.6, 0, "F"),                      # XT30UPB vertical, pad1 (-) 41.8 / pad2 (+) 46.8
    "J3": (34.0, 28.8, 0, "F"),                      # NTC, JST-PH vertical
    # boost
    "L2": (28.4, 13.6, 180, "F"),
    "U4": (21.0, 13.6, 180, "F"),
    "C22": (24.05, 10.95, 270, "F"),                 # BOOT cap between pin 8 and the SW node
    # output
    "U5": (11.2, 12.4, 180, "F"),                    # IN pad faces the boost, OUT pad faces the header
    "C35": (10.2, 16.3, 270, "F"), "C36": (7.8, 16.1, 270, "F"), "C37": (10.3, 8.45, 0, "F"),
    "J6": (9.3, 28.8, 0, "F"),                       # AUX 5V, JST-PH vertical
    # user interface on the bottom edge (top side, visible / reachable from the edge)
    "SW1": (28.9, 29.8, 180, "F"),
    "D6": (15.5, 30.6, 0, "F"), "D7": (18.6, 30.6, 0, "F"), "D8": (21.7, 30.6, 0, "F"), "D9": (24.8, 30.6, 0, "F"),
    "D4": (52.2, 30.6, 0, "F"), "D5": (15.2, 23.6, 0, "F"),
    # supervisor on the bottom side
    "U7": (30.0, 22.0, 0, "B"),
    "R11": (29.7, 18.25, 0, "B"), "R10": (32.7, 18.25, 180, "B"),  # ILIM gate pull-downs in U7 pin order
    "U8": (22.0, 23.0, 180, "B"),                    # oscillator pins towards Y1
    "Y1": (22.0, 19.6, 0, "B"),
    "U6": (37.0, 24.6, 0, "B"),
    "U3": (48.2, 22.6, 0, "B"),
    "Q5": (12.6, 10.0, 0, "B"), "Q6": (16.8, 10.0, 0, "B"),
    "J4": (6.6, 21.0, 0, "B"),
}
# side for auto-placed parts (default: side of the anchor IC)
SIDE = {}
for r in ["R7", "R8", "R9", "R10", "R11", "Q2", "Q3", "R12", "R13", "R14", "R15", "JP1", "R5", "R6",
          "Q4", "R16", "R23", "R24", "R25", "C24", "C25", "R20", "R22", "C23", "R21", "R26", "R27", "JP2",
          "R28", "R29", "R30", "R31", "R32", "C34", "C32", "C33", "R17",
          "R1", "R2", "R3", "R4", "C5", "R18", "R19", "C17", "C16", "R34", "R35", "C42", "R40", "R41", "R42",
          "R43", "R44", "R45", "R46", "R47", "R48", "R49", "R50", "R51", "C44", "C38", "C39", "C40", "C41", "C43",
          "R36", "R37", "R38", "R39", "R33",
          "TP1", "TP2", "TP3", "TP4", "TP5", "TP6", "TP7", "TP8"]:
    SIDE[r] = "B"
# explicit anchors (ref -> IC whose pin it serves); others are derived from the nets
ANCHOR = {"R17": "D4", "R33": "D5", "R36": "D6", "R37": "D7", "R38": "D8", "R39": "D9",
          "C1": "J1", "R1": "U1", "R2": "U1", "R3": "Q1", "R4": "Q1", "C5": "Q1",
          "C44": "J5", "R45": "Q5", "R46": "Q6", "R47": "U7", "R48": "U7", "R49": "U7", "R50": "U7", "R51": "J5",
          "R34": "U7", "R35": "U7", "C42": "U7", "R18": "U7", "R19": "U7", "C17": "U7",
          "R16": "Q4", "Q4": "SW1", "C38": "U6", "C39": "U6", "R43": "U8", "R44": "U8",
          "C35": "U5", "C36": "U5", "C37": "U5", "R26": "U4", "R27": "U4", "JP2": "U4",
          "TP1": "Q1", "TP2": "L2", "TP3": "F1", "TP4": "U4", "TP5": "U5", "TP6": "U6", "TP7": "U7", "TP8": "U2",
          "C14": "U2", "C15": "U2", "C11": "L1", "C12": "L1", "C13": "U2", "C18": "L2", "C19": "L2", "C20": "U4",
          "C26": "U4", "C27": "U4", "C28": "U4", "C29": "U4", "C30": "U4", "C31": "U4",
          "C6": "U2", "C7": "U2", "C8": "U2", "C16": "U3", "R12": "U2", "R13": "U2", "R14": "U2", "R15": "U2",
          "JP1": "J3"}

ICS = ["U1", "U2", "U3", "U4", "U5", "U6", "U7", "U8", "Q1", "J1", "J5", "L1", "L2", "F1", "J2", "J3", "SW1",
       "D4", "D5", "D6", "D7", "D8", "D9", "Y1", "Q5", "Q6", "J4", "J6"]
PRIORITY = ["C", "R", "L", "Q", "D", "J", "T"]          # caps first (decoupling closest)

# ------------------------------------------------------------------ geometry helpers
def load_fp(fpid):
    lib, name = fpid.split(":")
    path = os.path.join(PRJ, "lib", lib + ".pretty") if lib == "UPS_RevB" else os.path.join(KIFP, lib + ".pretty")
    f = pcbnew.FootprintLoad(path, name)
    if f is None:
        raise SystemExit("footprint not found: " + fpid)
    f.SetFPID(pcbnew.LIB_ID(lib, name))
    return f

def rect_of(f, clearance=0.15):
    """courtyard bbox (mm, absolute) of a placed footprint, on its own side"""
    lay = pcbnew.B_CrtYd if f.IsFlipped() else pcbnew.F_CrtYd
    poly = f.GetCourtyard(lay)
    bb = poly.BBox() if poly.OutlineCount() else f.GetBoundingBox(False)
    return (bb.GetLeft() / 1e6 - OX - clearance, bb.GetTop() / 1e6 - OY - clearance,
            bb.GetRight() / 1e6 - OX + clearance, bb.GetBottom() / 1e6 - OY + clearance)

def tht_rects(f, margin=0.35):
    out = []
    for p in f.Pads():
        if p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH):
            bb = p.GetBoundingBox()
            out.append((bb.GetLeft() / 1e6 - OX - margin, bb.GetTop() / 1e6 - OY - margin,
                        bb.GetRight() / 1e6 - OX + margin, bb.GetBottom() / 1e6 - OY + margin))
    return out

def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]

def place(f, x, y, rot, side):
    if f.IsFlipped():
        f.Flip(f.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    f.SetOrientationDegrees(0)
    f.SetPosition(V(x, y))
    if side == "B":
        f.Flip(V(x, y), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    f.SetOrientationDegrees(rot)

# ------------------------------------------------------------------ build
def main():
    comps, nets = read_netlist()
    board = pcbnew.NewBoard(PCB)
    board.SetCopperLayerCount(4)
    ds = board.GetDesignSettings()
    ds.SetBoardThickness(mm(1.6))

    netinfo = {}
    for name in sorted(nets):
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        netinfo[name] = ni
    pin_net = {}
    for name, nodes in nets.items():
        for r, p in nodes:
            pin_net[(r, p)] = name

    fps = {}
    for ref, c in sorted(comps.items()):
        f = load_fp(c["fp"])
        f.SetReference(ref)
        f.SetValue(c["value"])
        sheet = c["sheet_ts"]
        f.SetPath(pcbnew.KIID_PATH(sheet + c["ts"]))
        f.SetSheetname(c["props"].get("Sheetname", ""))
        f.SetSheetfile(c["props"].get("Sheetfile", ""))
        if c["dnp"]:
            f.SetDNP(True)
        if re.match(r"(H|TP|JP)\d", ref):              # in_bom = no on the schematic symbols
            f.SetExcludedFromBOM(True)
        # dense board: only ICs, connectors, the fuse, the switch and LEDs keep a silk reference;
        # every part still has its reference on the Fab layer (assembly drawing)
        if ref[0] in "RCQYHL" or ref.startswith("TP") or ref.startswith("JP"):
            f.Reference().SetVisible(False)
        for pad in f.Pads():
            n = pin_net.get((ref, pad.GetNumber()))
            if n:
                pad.SetNet(netinfo[n])
            if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH and pad.GetDrillSize().x < mm(0.35):
                pad.SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)      # thermal vias: no spokes
        board.Add(f)
        fps[ref] = f

    # ---- fixed parts
    occ = {"F": [], "B": []}
    edge = 0.3
    keep = [  # header band (both sides) is taken by J5 itself; mounting holes by H1..H4
    ]
    for ref, (x, y, rot, side) in FIXED.items():
        f = fps[ref]
        place(f, x, y, rot, side)
        r = rect_of(f, 0.1)
        occ[side].append((r, ref))
        other = "B" if side == "F" else "F"
        if ref.startswith("H"):
            occ[other].append((r, ref))
        else:
            for tr in tht_rects(f):
                occ[other].append((tr, ref + "_pth"))

    # the Pi's 40-pin header seen from above: odd pins on the inner row, even pins towards the edge
    for p in fps["J5"].Pads():
        n = int(p.GetNumber()); q = p.GetPosition()
        want = (8.38 + 2.54 * ((n - 1) // 2), 5.60 if n % 2 else 3.06)
        got = (q.x / 1e6 - OX, q.y / 1e6 - OY)
        if math.hypot(got[0] - want[0], got[1] - want[1]) > 0.01:
            raise SystemExit("J5 pin %d at %.2f,%.2f, the Pi has it at %.2f,%.2f" % ((n,) + got + want))

    for side in ("F", "B"):
        L = occ[side]
        for i in range(len(L)):
            for j in range(i + 1, len(L)):
                if overlap(L[i][0], L[j][0]) and not (L[i][1].endswith("_pth") and L[j][1].endswith("_pth")):
                    print("WARNING fixed overlap %s: %s / %s" % (side, L[i][1], L[j][1]))
    # ---- automatic placement of the rest
    def ref_key(r):
        m = re.match(r"([A-Z]+)(\d+)", r)
        return (PRIORITY.index(m.group(1)[0]) if m.group(1)[0] in PRIORITY else 9, int(m.group(2)))

    def anchor_of(ref):
        if ref in ANCHOR:
            return ANCHOR[ref]
        mynets = {pin_net[(ref, p.GetNumber())] for p in fps[ref].Pads() if (ref, p.GetNumber()) in pin_net}
        mynets = {n for n in mynets if short(n) not in ("GND",)}
        best, score = None, 0
        for ic in ICS:
            if ic not in fps: continue
            icn = {pin_net.get((ic, p.GetNumber())) for p in fps[ic].Pads()}
            s = len(mynets & icn)
            if s > score: best, score = ic, s
        return best

    def target_of(ref, anc):
        mynets = [pin_net[(ref, p.GetNumber())] for p in fps[ref].Pads() if (ref, p.GetNumber()) in pin_net]
        mynets = [n for n in mynets if short(n) != "GND"]
        a = fps[anc]
        for p in a.Pads():
            if pin_net.get((anc, p.GetNumber())) in mynets:
                q = p.GetPosition()
                return q.x / 1e6 - OX, q.y / 1e6 - OY
        q = a.GetPosition()
        return q.x / 1e6 - OX, q.y / 1e6 - OY

    todo = sorted([r for r in fps if r not in FIXED], key=ref_key)
    # anchors must be placed before the parts that hang on them
    placed = set(FIXED)
    ordered = []
    while todo:
        for r in list(todo):
            a = anchor_of(r)
            if a is None or a in placed or a not in todo:
                ordered.append(r); todo.remove(r); placed.add(r)
                break
    report = []
    for ref in ordered:
        f = fps[ref]
        anc = anchor_of(ref)
        side = SIDE.get(ref) or (("B" if fps[anc].IsFlipped() else "F") if anc else "B")
        tx, ty = target_of(ref, anc) if anc else (W / 2, H / 2)
        best = None
        for radius in [i * 0.25 for i in range(0, 120)]:
            n = max(1, int(2 * math.pi * radius / 0.25))
            for k in range(n):
                ang = 2 * math.pi * k / n
                x = round((tx + radius * math.cos(ang)) * 4) / 4
                y = round((ty + radius * math.sin(ang)) * 4) / 4
                for rot in (0, 90):
                    place(f, x, y, rot, side)
                    r = rect_of(f, 0.1)
                    if r[0] < edge or r[1] < edge or r[2] > W - edge or r[3] > H - edge:
                        continue
                    if any(overlap(r, o) for o, _ in occ[side]):
                        continue
                    if f.HasThroughHolePads() and any(overlap(t, o) for t in tht_rects(f) for o, _ in occ["F" if side == "B" else "B"]):
                        continue
                    best = (x, y, rot, r)
                    break
                if best: break
            if best: break
        if not best:
            raise SystemExit("no room for " + ref)
        x, y, rot, r = best
        place(f, x, y, rot, side)
        occ[side].append((r, ref))
        report.append((ref, anc, side, x, y, rot, math.hypot(x - tx, y - ty)))

    # ---- outline with 1 mm corner radius
    rr = 1.0
    def seg(a, b):
        s = pcbnew.PCB_SHAPE(board); s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(V(*a)); s.SetEnd(V(*b)); s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(mm(0.1)); board.Add(s)
    def arc(c, start, mid, end):
        s = pcbnew.PCB_SHAPE(board); s.SetShape(pcbnew.SHAPE_T_ARC)
        s.SetArcGeometry(V(*start), V(*mid), V(*end)); s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(mm(0.1)); board.Add(s)
    k = rr * (1 - math.sqrt(0.5))
    seg((rr, 0), (W - rr, 0)); seg((W, rr), (W, H - rr)); seg((W - rr, H), (rr, H)); seg((0, H - rr), (0, rr))
    arc(None, (W - rr, 0), (W - k, k), (W, rr)); arc(None, (W, H - rr), (W - k, H - k), (W - rr, H))
    arc(None, (rr, H), (k, H - k), (0, H - rr)); arc(None, (0, rr), (k, k), (rr, 0))

    # ---- texts
    def text(s, x, y, layer, size=0.8, mirror=False):
        t = pcbnew.PCB_TEXT(board); t.SetText(s); t.SetPosition(V(x, y)); t.SetLayer(layer)
        t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size))); t.SetTextThickness(mm(size * 0.15))
        if mirror: t.SetMirrored(True)
        board.Add(t)
    # footprint-supplied silk letters are replaced by our own, placed where they stay readable
    for f in fps.values():
        for g in list(f.GraphicalItems()):
            if isinstance(g, pcbnew.PCB_TEXT) and g.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS):
                f.Remove(g)
    # silk text must stay off pads, holes, bodies, the board edge and other text
    ink = {"F": [], "B": []}
    for ref, f in fps.items():
        sd = "B" if f.IsFlipped() else "F"
        ink[sd].append(rect_of(f, 0.15))
        for t in tht_rects(f, 0.15): ink["B" if sd == "F" else "F"].append(t)
    def label(s, cx, cy, side, size=0.8, reach=6.0, refobj=None):
        """put text at the nearest free spot to (cx, cy)"""
        w, h = len(s) * size * 0.95 + 0.1, size * 1.25
        best = None
        for i in range(-int(reach / 0.2), int(reach / 0.2) + 1):
            for j in range(-int(reach / 0.2), int(reach / 0.2) + 1):
                x, y = cx + i * 0.2, cy + j * 0.2; d = math.hypot(i, j)
                if best and d >= best[0]: continue
                r = (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
                if r[0] < 0.3 or r[1] < 0.3 or r[2] > W - 0.3 or r[3] > H - 0.3: continue
                if any(overlap(r, o) for o in ink[side]): continue
                best = (d, x, y, r)
        if not best: return False
        ink[side].append(best[3])
        lay = pcbnew.F_SilkS if side == "F" else pcbnew.B_SilkS
        if refobj is None:
            text(s, best[1], best[2], lay, size, side == "B")
        else:
            refobj.SetPosition(V(best[1], best[2])); refobj.SetTextAngleDegrees(0); refobj.SetLayer(lay)
            refobj.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size))); refobj.SetTextThickness(mm(size * 0.15))
            refobj.SetKeepUpright(False)
        return True
    missing = []
    for s_, x, y, sd, sz in [("+", 46.8, 24.8, "F", 0.8), ("-", 41.8, 24.8, "F", 0.8), ("BAT", 44.3, 24.8, "F", 0.8),
                             ("5V", 8.6, 25.6, "F", 0.8), ("G", 11.6, 25.6, "F", 0.8), ("NTC", 35.0, 25.6, "F", 0.8),
                             ("PWR", 28.9, 27.0, "F", 0.8), ("CHG", 52.2, 29.2, "F", 0.8), ("OPI3W UPS RevB", 25.0, 25.0, "F", 0.9),
                             ("UPDI", 6.6, 23.2, "B", 0.8), ("VBUS", 51.2, 15.6, "B", 0.7), ("BAT", 42.0, 18.6, "B", 0.7),
                             ("5V", 10.0, 17.2, "B", 0.7), ("3V3", 39.5, 18.5, "B", 0.7), ("GND", 42.2, 17.4, "B", 0.7),
                             ("SYS", 33.2, 12.8, "B", 0.7), ("OPI3W UPS RevB", 52.0, 24.0, "B", 1.0)]:
        if not label(s_, x, y, sd, sz, 0.8 if s_ in "+-" else 6.0):
            if s_ in "+-": raise SystemExit("battery polarity mark does not fit next to its pad")
            missing.append(s_)
    for ref in sorted(fps):
        f = fps[ref]; r = f.Reference()
        if not r.IsVisible(): continue
        c = f.GetBoundingBox(False).GetCenter()
        if ref in ("J2", "J3", "J6", "SW1", "D4") or not label(ref, c.x / 1e6 - OX, c.y / 1e6 - OY, "B" if f.IsFlipped() else "F", 0.7, 4.5, r):
            r.SetVisible(False)
            if ref not in ("J2", "J3", "J6", "SW1", "D4"): missing.append(ref)
    print("silk text without room (reference only on Fab):", missing)

    pcbnew.SaveBoard(PCB, board)
    json.dump(report, open(os.path.join(PRJ, "build", "placement.json"), "w"), indent=0)
    far = sorted(report, key=lambda r: -r[6])[:8]
    print("placed %d parts, farthest from target:" % len(fps), ", ".join("%s %.1fmm" % (r[0], r[6]) for r in far))

if __name__ == "__main__":
    main()
