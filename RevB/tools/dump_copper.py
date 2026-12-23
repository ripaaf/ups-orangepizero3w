"""filled copper of the power nets -> build/copper.json (KiCad's python)"""
import os, json, pcbnew
PRJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
b = pcbnew.LoadBoard(os.path.join(PRJ, "OPI3W_UPS_RevB.kicad_pcb"))
P = {"SYS", "BAT", "BAT_CONN", "VBUS", "VBUS_RAW", "PMID", "SW_CHG", "BOOST_SW", "BOOST_OUT", "5V_OUT", "GND"}
LN = {"F": pcbnew.F_Cu, "1": pcbnew.In1_Cu, "I": pcbnew.In2_Cu, "B": pcbnew.B_Cu}
out = {}
def chain(c): return [[c.CPoint(i).x / 1e6 - 100, c.CPoint(i).y / 1e6 - 100] for i in range(c.PointCount())]
def add(net, l, s):
    n = net.split("/")[-1]
    if n not in P: return
    s.Fracture()
    for i in range(s.OutlineCount()): out.setdefault(n, {}).setdefault(l, []).append(chain(s.Outline(i)))
for z in b.Zones():
    for l, k in LN.items():
        if z.IsOnLayer(k): add(z.GetNetname(), l, pcbnew.SHAPE_POLY_SET(z.GetFilledPolysList(k)))
for t in b.GetTracks():
    for l, k in LN.items():
        if t.IsOnLayer(k):
            s = pcbnew.SHAPE_POLY_SET(); t.TransformShapeToPolygon(s, k, 0, 5000, pcbnew.ERROR_INSIDE); add(t.GetNetname(), l, s)
pads = []
for f in b.GetFootprints():
    for p in f.Pads():
        n = p.GetNetname().split("/")[-1]
        if n not in P: continue
        for l, k in LN.items():
            if p.IsOnLayer(k): 
                s = pcbnew.SHAPE_POLY_SET(); p.TransformShapeToPolygon(s, k, 0, 5000, pcbnew.ERROR_INSIDE); add(p.GetNetname(), l, s)
        c = p.GetPosition(); pads.append([f.GetReference() + "." + p.GetNumber(), n, c.x / 1e6 - 100, c.y / 1e6 - 100, "F" if p.IsOnLayer(pcbnew.F_Cu) else "B", p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH, chain(p.GetEffectivePolygon(LN["F" if p.IsOnLayer(pcbnew.F_Cu) else "B"], pcbnew.ERROR_INSIDE).Outline(0))])
vias = [[t.GetNetname().split("/")[-1], t.GetPosition().x / 1e6 - 100, t.GetPosition().y / 1e6 - 100] for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T]
json.dump(dict(copper=out, pads=pads, vias=vias), open(os.path.join(PRJ, "build", "copper.json"), "w"))
