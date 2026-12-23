"""
Place + route the Rev B board (run with KiCad's python):
    "C:/Program Files/KiCad/9.0/bin/python.exe" tools/route_pcb.py [--keep-placement] [iterations]
    ... tools/route_pcb.py --antenna      only re-apply the antenna keepout and refill the pours

 1. gen_pcb.py writes the unrouted board
 2. design rules + net classes (JLCPCB 4-layer: 0.15/0.15 mm, vias 0.5/0.3 mm)
 3. the high-current nets get hand-drawn copper pours + via arrays (POURS / VIA_ARRAYS)
 4. router.c (negotiated-congestion maze router) routes everything else around them;
    In1.Cu stays an unbroken GND plane, every GND pad gets its own via to it
 5. tracks, vias, pours, GND fill and GND stitching are written to the .kicad_pcb
Check the result with check_pcb.py (DRC) and sim/pcb_ir.py (copper resistance).
"""
import os, sys, subprocess, json, math
import pcbnew
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcb_geo
PRJ = os.path.dirname(HERE)
PCB = os.path.join(PRJ, "OPI3W_UPS_RevB.kicad_pcb")
BUILD = os.path.join(PRJ, "build")
OX, OY, W, H = 100.0, 100.0, 65.0, 32.0
VIA_D, VIA_H = 0.5, 0.3
LAYER = {"F": pcbnew.F_Cu, "I": pcbnew.In2_Cu, "B": pcbnew.B_Cu}

# no copper on any layer over the Wi-Fi antenna of the Orange Pi below (area taken from Rev A,
# which goes on to y = 12.65; here the shield of the USB-C connector starts at y = 11)
ANTENNA = (59.94, 6.1, 65.0, 10.9)

def mm(v): return pcbnew.FromMM(float(v))
def V(x, y): return pcbnew.VECTOR2I(mm(OX + x), mm(OY + y))
def short(n): return n.split("/")[-1]

POWER = {"SYS", "BAT", "BAT_CONN", "VBUS", "VBUS_RAW", "PMID", "SW_CHG", "BOOST_SW", "BOOST_OUT", "5V_OUT"}
def rect(x0, y0, x1, y1): return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]

# copper pours of the high-current nets: (net, layer, polygon)
POURS = [
    ("VBUS_RAW", "F", [(52.6, 10.1), (54.7, 10.1), (54.7, 12.7), (56.8, 12.7), (56.8, 13.35), (58.2, 13.35), (58.2, 13.95),
                       (56.8, 13.95), (56.8, 14.5), (54.1, 14.5), (54.1, 16.6), (52.5, 16.6), (52.5, 13.0), (52.6, 13.0)]),
    ("VBUS_RAW", "I", rect(55.5, 12.8, 57.1, 18.9)),
    ("VBUS_RAW", "F", rect(56.0, 17.95, 58.2, 18.75)),
    ("VBUS",     "F", [(49.6, 9.4), (52.1, 9.2), (52.1, 12.6), (51.2, 12.8), (51.2, 14.2), (49.4, 14.2), (49.4, 15.9), (48.2, 15.9),
                       (48.2, 15.0), (46.95, 15.0), (46.95, 14.7), (48.2, 14.7), (48.2, 12.0), (49.6, 12.0)]),
    ("PMID",     "F", [(46.0, 15.2), (46.3, 15.2), (46.3, 16.2), (50.2, 16.2), (50.2, 17.7), (46.6, 17.7), (46.6, 16.4), (46.0, 16.4)]),
    ("SW_CHG",   "F", [(44.0, 15.2), (44.8, 15.2), (44.8, 17.6), (41.7, 17.6), (41.7, 18.2), (39.2, 18.2), (39.2, 14.6), (41.7, 14.6), (41.7, 16.2), (44.0, 16.2)]),
    ("SYS",      "F", [(28.9, 10.7), (36.2, 10.7), (36.2, 12.9), (37.7, 12.9), (37.7, 11.5), (39.3, 11.5), (39.3, 12.95), (43.2, 12.95),
                       (43.2, 13.2), (43.95, 13.2), (43.95, 14.0), (43.2, 14.0), (43.2, 14.35), (35.9, 14.35), (35.9, 18.4), (34.9, 18.4),
                       (34.9, 22.1), (33.4, 22.1), (33.4, 20.9), (30.9, 20.9), (30.9, 19.4), (33.2, 19.4), (33.2, 16.6), (28.9, 16.6)]),
    ("BAT",      "F", [(41.3, 7.8), (43.3, 7.8), (43.3, 12.2), (43.95, 12.2), (43.95, 12.75), (41.3, 12.75)]),
    ("BAT",      "I", [(39.6, 7.7), (43.6, 7.7), (43.6, 18.5), (43.6, 25.3), (39.6, 25.3)]),
    ("BAT",      "F", rect(39.6, 19.9, 43.3, 25.2)),
    ("BAT_CONN", "F", [(47.3, 20.1), (49.3, 20.1), (49.3, 30.3), (45.1, 30.3), (45.1, 26.7), (47.3, 26.7)]),
    ("BOOST_SW", "F", [(22.3, 12.65), (23.3, 12.65), (23.3, 11.2), (24.9, 11.2), (24.9, 10.8), (27.7, 10.8), (27.7, 16.4), (24.4, 16.4), (24.4, 14.5), (22.3, 14.5)]),
    ("BOOST_OUT","F", [(11.3, 8.3), (16.2, 8.3), (16.2, 12.7), (19.7, 12.7), (19.7, 14.0), (18.4, 14.0), (18.4, 15.6), (17.5, 15.6),
                       (17.5, 18.8), (11.8, 18.8), (11.8, 14.1), (11.3, 14.1), (11.3, 13.4), (11.6, 13.4), (11.6, 13.85), (13.1, 13.85),
                       (13.1, 11.0), (11.6, 11.0), (11.6, 11.4), (11.3, 11.4)]),
    ("5V_OUT",   "F", [(6.45, 1.0), (12.0, 1.0), (12.0, 4.3), (11.1, 4.3), (11.1, 11.4), (10.8, 11.4), (10.8, 11.0), (6.45, 11.0)]),
    ("5V_OUT",   "I", [(6.45, 1.0), (12.0, 1.0), (12.0, 4.3), (11.1, 4.3), (11.1, 11.1), (6.45, 11.1)]),
    ("5V_OUT",   "F", [(3.5, 13.95), (10.5, 13.95), (10.8, 13.75), (10.8, 13.4), (11.1, 13.4), (11.1, 15.5), (5.5, 15.5), (5.5, 21.9),
                       (10.2, 24.6), (10.2, 29.8), (8.1, 29.8), (8.1, 26.4), (3.5, 22.8)]),
]
# pour necks no other net may enter: both ends of the eFuse IN / OUT pads
NECKS = [
    ("5V_OUT",    "F", [(10.8, 11.3), (10.8, 10.9), (10.5, 10.6), (10.5, 10.0), (11.1, 10.0), (11.1, 11.3)]),
    ("5V_OUT",    "F", [(10.8, 13.5), (10.8, 13.9), (10.5, 14.2), (10.5, 14.6), (11.1, 14.6), (11.1, 13.5)]),
    ("BOOST_OUT", "F", [(11.6, 11.3), (11.6, 10.9), (11.9, 10.6), (11.9, 10.0), (11.3, 10.0), (11.3, 11.3)]),
    ("BOOST_OUT", "F", [(11.6, 13.5), (11.6, 13.9), (11.9, 14.2), (11.9, 14.6), (11.3, 14.6), (11.3, 13.5)]),
]
# rectangles filled with as many legal vias as fit: (net, x0, y0, x1, y1, pitch)
VIA_ARRAYS = [
    ("VBUS_RAW", 55.75, 13.2, 56.7, 14.3, 0.6), ("VBUS_RAW", 56.2, 18.1, 56.8, 18.7, 0.6),
    ("BAT", 42.9, 8.0, 43.3, 11.8, 0.6), ("BAT", 41.5, 8.0, 42.8, 8.6, 0.6), ("BAT", 41.5, 10.75, 42.8, 11.1, 0.6),
    ("BAT", 39.9, 20.2, 41.5, 25.0, 0.6),
    ("5V_OUT", 7.0, 7.3, 10.9, 10.9, 0.8),
    # thermal vias of exposed pads that have none in the footprint
    ("GND", 52.1, 25.1, 53.9, 26.9, 0.8), ("GND", 29.1, 21.1, 30.9, 22.9, 0.8), ("GND", 48.2, 22.3, 48.2, 22.9, 0.6),
    # input / output capacitor returns
    ("GND", 18.2, 11.3, 18.5, 12.2, 0.6),
]
EP_VIA = {"U1.25", "U7.25", "U3.9"}                  # pads that may carry vias inside

def rules(board):
    ds = board.GetDesignSettings()
    ds.m_MinClearance = mm(0.15); ds.m_TrackMinWidth = mm(0.15)
    ds.m_ViasMinSize = mm(0.5); ds.m_MinThroughDrill = mm(0.2)   # 0.2: thermal vias in the TPS61088 / BQ25895 pads
    ds.m_ViasMinAnnularWidth = mm(0.1); ds.m_HoleToHoleMin = mm(0.25); ds.m_HoleClearance = mm(0.2)
    ds.m_CopperEdgeClearance = mm(0.25)
    ds.m_MinResolvedSpokes = 1                       # every GND pad also has the In1 plane
    ds.m_MinSilkTextHeight = mm(0.7); ds.m_MinSilkTextThickness = mm(0.1)
    ns = ds.m_NetSettings
    d = ns.GetDefaultNetclass()
    d.SetTrackWidth(mm(0.15)); d.SetClearance(mm(0.15)); d.SetViaDiameter(mm(VIA_D)); d.SetViaDrill(mm(VIA_H))
    p = pcbnew.NETCLASS("Power")
    p.SetTrackWidth(mm(0.2)); p.SetClearance(mm(0.15)); p.SetViaDiameter(mm(VIA_D)); p.SetViaDrill(mm(VIA_H))
    ns.SetNetclass("Power", p)
    for name in [str(n) for n in board.GetNetsByName().keys()]:
        if short(name) in POWER or name == "GND":
            ns.SetNetclassPatternAssignment(name, "Power")
    board.SynchronizeNetsAndNetClasses(True)

def zone(board, net, layer, pts, prio, clearance, thermal):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer); z.SetNet(board.FindNet(net))
    ol = z.Outline(); ol.NewOutline()
    for x, y in pts: ol.Append(mm(OX + x), mm(OY + y))
    z.SetAssignedPriority(prio); z.SetLocalClearance(mm(clearance)); z.SetMinThickness(mm(0.2))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THT_THERMAL if thermal else pcbnew.ZONE_CONNECTION_FULL)
    z.SetThermalReliefGap(mm(0.2)); z.SetThermalReliefSpokeWidth(mm(0.35))
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    board.Add(z)

def antenna_keepout(board):
    x0, y0, x1, y1 = ANTENNA
    for z in [z for z in board.Zones() if z.GetIsRuleArea()]: board.Delete(z)
    n = 0
    for v in [v for v in board.GetTracks() if v.GetClass() == "PCB_VIA" and v.GetNetname() == "GND"]:
        x, y, m = pcbnew.ToMM(v.GetPosition().x) - OX, pcbnew.ToMM(v.GetPosition().y) - OY, VIA_D / 2 + 0.05
        if x0 - m < x < x1 + m and y0 - m < y < y1 + m: board.Delete(v); n += 1
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True); z.SetZoneName("ORANGE_PI_ANTENNA_KEEPOUT")
    z.SetLayerSet(pcbnew.LSET.AllCuMask(4))
    z.SetDoNotAllowTracks(True); z.SetDoNotAllowVias(True); z.SetDoNotAllowPads(True)
    z.SetDoNotAllowCopperPour(True); z.SetDoNotAllowFootprints(False)
    ol = z.Outline(); ol.NewOutline()
    for x, y in rect(*ANTENNA): ol.Append(mm(OX + x), mm(OY + y))
    board.Add(z)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    print("antenna keepout: %d stitching vias removed" % n)

def dpoly(p, x, y):
    ins = False; best = 1e9; j = len(p) - 1
    for i in range(len(p)):
        (xi, yi), (xj, yj) = p[i], p[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi: ins = not ins
        dx, dy = xi - xj, yi - yj; L = dx * dx + dy * dy
        t = max(0, min(1, ((x - xj) * dx + (y - yj) * dy) / L)) if L else 0
        best = min(best, math.hypot(xj + t * dx - x, yj + t * dy - y)); j = i
    return 0 if ins else best

def via_arrays(geo):
    out = []
    for net, x0, y0, x1, y1, pitch in VIA_ARRAYS:
        n0 = len(out)
        for j in range(int((y1 - y0) / pitch + 1.001)):
            for i in range(int((x1 - x0) / pitch + 1.001)):
                x, y = round(x0 + i * pitch, 1), round(y0 + j * pitch, 1)
                ok = True
                for p in geo["pads"]:
                    if abs(p["x"] - x) > 5 or abs(p["y"] - y) > 5: continue
                    d = dpoly(p["poly"], x, y)
                    same = short(p["net"]) == net
                    if not same and d < VIA_D / 2 + 0.16: ok = False
                    if same and p["drill"] and d < VIA_D / 2 + 0.05: ok = False
                    if same and not p["drill"] and d < VIA_D / 2 and "%s.%s" % (p["ref"], p["num"]) not in EP_VIA: ok = False
                if any(math.hypot(a - x, b - y) < 0.57 for _, a, b in out): ok = False
                if ok: out.append((net, x, y))
        print("  via array %-9s %d" % (net, len(out) - n0))
    return out

def main():
    if "--antenna" in sys.argv:
        board = pcbnew.LoadBoard(PCB)
        antenna_keepout(board)
        return pcbnew.SaveBoard(PCB, board)
    if "--keep-placement" not in sys.argv:
        subprocess.run([sys.executable, os.path.join(HERE, "gen_pcb.py")], check=True)
    iters = next((a for a in sys.argv[1:] if a.isdigit()), "150")
    board = pcbnew.LoadBoard(PCB)
    geo = pcb_geo.dump(board)
    json.dump(geo, open(os.path.join(BUILD, "geo.json"), "w"))
    nets = geo["nets"]; idx = {n: i for i, n in enumerate(nets)}; full = {short(n): n for n in nets}
    vias = via_arrays(geo)
    L = {"F": 0, "I": 1, "B": 2}
    with open(os.path.join(BUILD, "route_in.txt"), "w") as f:
        f.write("%g %g %d\n" % (W, H, len(nets)))
        for i, n in enumerate(nets):
            f.write("N %d %d %d\n" % (i, 1 if short(n) in POWER or n == "GND" else 0, n == "GND"))
        for p in geo["pads"]:
            f.write("P %d %d %d %g %d %s\n" % (idx.get(p["net"], -1), sum(1 << L[c] for c in p["side"]), not p["drill"], p["drill"],
                                             len(p["poly"]), " ".join("%g %g" % tuple(q) for q in p["poly"])))
        for n, x, y in vias: f.write("V %d %g %g\n" % (idx[full[n]], x, y))
        for n, l, pts in POURS:
            f.write("Z %d %d %d %s\n" % (idx[full[n]], L[l], len(pts), " ".join("%g %g" % q for q in pts)))
        for n, l, pts in NECKS:
            f.write("K %d %d %d %s\n" % (idx[full[n]], L[l], len(pts), " ".join("%g %g" % q for q in pts)))
    exe = os.path.join(BUILD, "router.exe")
    subprocess.run(["gcc", "-O2", "-o", exe, os.path.join(HERE, "router.c"), "-lm"], check=True)
    r = subprocess.run([exe, os.path.join(BUILD, "route_in.txt"), os.path.join(BUILD, "route_out.txt"), iters], capture_output=True, text=True)
    print(r.stderr)
    tracks, allv, stitch = [], [(full[n], x, y) for n, x, y in vias], []
    for ln in open(os.path.join(BUILD, "route_out.txt")):
        t = ln.split()
        if t[0] == "T": tracks.append(dict(net=nets[int(t[1])], l="FIB"[int(t[2])], w=float(t[3]), x1=float(t[4]), y1=float(t[5]), x2=float(t[6]), y2=float(t[7])))
        elif t[0] == "A": allv.append((nets[int(t[1])], float(t[2]), float(t[3])))
        elif t[0] == "S": stitch.append(("GND", float(t[1]), float(t[2])))
        elif t[0] == "F": print("PROBLEM net %s conflicts %s failed %s" % (nets[int(t[1])], t[2], t[3]))
    allv += stitch
    json.dump(dict(tracks=tracks, vias=[dict(net=n, x=x, y=y, d=VIA_D) for n, x, y in allv]), open(os.path.join(BUILD, "route.json"), "w"))

    board = pcbnew.LoadBoard(PCB)
    rules(board)
    board.SetLayerType(pcbnew.In1_Cu, pcbnew.LT_POWER)
    code = {n: board.FindNet(n).GetNetCode() for n in nets}
    for t in tracks:
        s = pcbnew.PCB_TRACK(board)
        s.SetStart(V(t["x1"], t["y1"])); s.SetEnd(V(t["x2"], t["y2"])); s.SetWidth(mm(t["w"])); s.SetLayer(LAYER[t["l"]]); s.SetNetCode(code[t["net"]])
        board.Add(s)
    for n, x, y in allv:
        v = pcbnew.PCB_VIA(board)
        v.SetPosition(V(x, y)); v.SetWidth(mm(VIA_D)); v.SetDrill(mm(VIA_H)); v.SetNetCode(code[n]); v.SetViaType(pcbnew.VIATYPE_THROUGH)
        board.Add(v)
    for i, (n, l, pts) in enumerate(POURS):
        zone(board, full[n], LAYER[l], pts, 10 + i, 0.15, False)
    frame = rect(0.3, 0.3, W - 0.3, H - 0.3)
    zone(board, "GND", pcbnew.In1_Cu, frame, 0, 0.2, True)
    for l in LAYER.values(): zone(board, "GND", l, frame, 0, 0.2, True)
    antenna_keepout(board)          # also fills all zones
    pcbnew.SaveBoard(PCB, board)
    print("tracks %d, vias %d (%d stitching)" % (len(tracks), len(allv), len(stitch)))

if __name__ == "__main__":
    main()
