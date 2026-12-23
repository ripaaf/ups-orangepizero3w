"""
PCB sign-off: DRC with schematic parity + renders + fabrication outputs.
    python tools/check_pcb.py [--fab]
"""
import json, os, subprocess, sys
PRJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = r"C:/Program Files/KiCad/9.0/bin/kicad-cli.exe"
PCB = os.path.join(PRJ, "OPI3W_UPS_RevB.kicad_pcb")
B = os.path.join(PRJ, "build")

def run(*a):
    r = subprocess.run([CLI, *a], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr

rc, out = run("pcb", "drc", "--schematic-parity", "--severity-all", "--format", "json", "-o", os.path.join(B, "drc.json"), PCB)
run("pcb", "drc", "--schematic-parity", "--severity-all", "-o", os.path.join(B, "drc.rpt"), PCB)
d = json.load(open(os.path.join(B, "drc.json")))
summary = {}
for sec in ("violations", "unconnected_items", "schematic_parity"):
    items = d.get(sec, [])
    by = {}
    for v in items:
        k = (v.get("severity"), v.get("type"))
        by[k] = by.get(k, 0) + 1
    summary[sec] = by
    print("%-18s %d" % (sec, len(items)))
    for (sev, typ), n in sorted(by.items(), key=lambda x: -x[1]):
        print("     %-8s %-32s %d" % (sev, typ, n))

if "--render" in sys.argv or "--fab" in sys.argv:
    for side in ("top", "bottom"):
        run("pcb", "render", "--side", side, "--quality", "high", "--width", "1600", "--height", "900",
            "--zoom", "1.6", "-o", os.path.join(B, "render_%s.png" % side), PCB)
    run("pcb", "render", "--side", "top", "--perspective", "--rotate", "'-35,0,25'", "--quality", "high", "--width", "1600",
        "--height", "1000", "-o", os.path.join(B, "render_iso.png"), PCB)
if "--fab" in sys.argv:
    g = os.path.join(B, "gerbers")
    os.makedirs(g, exist_ok=True)
    print(run("pcb", "export", "gerbers", "--board-plot-params", "-o", g + os.sep, PCB)[1].strip()[-200:])
    print(run("pcb", "export", "drill", "--format", "excellon", "--generate-map", "--map-format", "pdf", "-o", g + os.sep, PCB)[1].strip()[-200:])
    print(run("pcb", "export", "pos", "--format", "csv", "--units", "mm", "--side", "both", "-o", os.path.join(B, "positions.csv"), PCB)[1].strip()[-200:])
    print(run("pcb", "export", "pdf", "--layers", "F.Cu,In1.Cu,In2.Cu,B.Cu,F.SilkS,B.SilkS,Edge.Cuts", "--mode-separate", "-o", os.path.join(B, "pcb_layers") + os.sep, PCB)[1].strip()[-200:])
