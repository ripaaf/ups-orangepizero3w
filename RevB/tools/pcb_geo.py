"""Dump the copper geometry of a board to JSON (run with KiCad's python); used by
route_pcb.py and the layout plots.   pcb_geo.py in.kicad_pcb out.json"""
import sys, json
import pcbnew
OX, OY = 100.0, 100.0
LAY = {"F": pcbnew.F_Cu, "I": pcbnew.In2_Cu, "B": pcbnew.B_Cu}
def poly(pad, layer, infl=0):
    s = pcbnew.SHAPE_POLY_SET()
    pad.TransformShapeToPolygon(s, layer, infl, pcbnew.FromMM(0.005), pcbnew.ERROR_OUTSIDE)
    o = s.Outline(0)
    return [[round(o.CPoint(i).x / 1e6 - OX, 4), round(o.CPoint(i).y / 1e6 - OY, 4)] for i in range(o.PointCount())]
def dump(board):
    pads = []
    for f in board.GetFootprints():
        for p in f.Pads():
            tht = p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH)
            if not tht and not p.IsOnCopperLayer(): continue
            side = "FIB" if tht else ("B" if p.IsOnLayer(pcbnew.B_Cu) else "F")
            c = p.GetPosition()
            d = dict(ref=f.GetReference(), num=p.GetNumber(), net=p.GetNetname(), side=side,
                     x=round(c.x / 1e6 - OX, 4), y=round(c.y / 1e6 - OY, 4),
                     npth=p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH,
                     drill=max(p.GetDrillSize().x, p.GetDrillSize().y) / 1e6 if tht else 0,
                     poly=poly(p, LAY[side[0]]))
            pads.append(d)
    return dict(pads=pads, nets=sorted({p["net"] for p in pads if p["net"]}))
if __name__ == "__main__":
    json.dump(dump(pcbnew.LoadBoard(sys.argv[1])), open(sys.argv[2], "w"))
