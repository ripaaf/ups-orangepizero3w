"""
DC copper check of the routed board: every high-current path is meshed (0.1 mm cells,
all layers, vias as 25 um barrels) and solved for resistance, voltage drop and
peak current density at the worst-case current.   python sim/pcb_ir.py
Outer layers 35 um, inner layers 17.5 um (standard JLCPCB 4-layer), copper at 60 C.
"""
import json, math, os, subprocess, sys
import numpy as np
from matplotlib.path import Path
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
import scipy.sparse as sp, scipy.sparse.linalg as sl
PRJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if "--no-dump" not in sys.argv:
    subprocess.run([r"C:/Program Files/KiCad/9.0/bin/python.exe", os.path.join(PRJ, "tools", "dump_copper.py")], check=True, capture_output=True)
D = json.load(open(os.path.join(PRJ, "build", "copper.json")))
G = 0.1; NX, NY = 651, 321; LAY = "F1IB"
RHO = 1.72e-8 * (1 + 0.0039 * 40); T = {"F": 35e-6, "1": 17.5e-6, "I": 17.5e-6, "B": 35e-6}
Z = {"F": 0.0, "1": 0.21e-3, "I": 1.28e-3, "B": 1.49e-3}
X, Y = np.meshgrid(np.arange(NX) * G, np.arange(NY) * G); PTS = np.c_[X.ravel(), Y.ravel()] + 1e-4
def raster(poly):
    p = np.array(poly); m = np.zeros(NX * NY, bool)
    a = (PTS[:, 0] >= p[:, 0].min()) & (PTS[:, 0] <= p[:, 0].max()) & (PTS[:, 1] >= p[:, 1].min()) & (PTS[:, 1] <= p[:, 1].max())
    i = np.flatnonzero(a); m[i] = Path(p).contains_points(PTS[i]); return m
# (name, net, source pads, sink pads, worst-case current A, max allowed mOhm)
PATHS = [
    ("USB-C -> Q1",          "VBUS_RAW",  ["J1.A4", "J1.A9", "J1.B4", "J1.B9"], ["Q1.1", "Q1.2", "Q1.3"], 2.91, 15),
    ("Q1 -> charger VBUS",   "VBUS",      ["Q1.5"], ["U2.1"], 2.91, 15),
    ("charger SW -> L1",     "SW_CHG",    ["U2.19", "U2.20"], ["L1.1"], 3.5, 10),
    ("L1 -> SYS pins",       "SYS",       ["L1.2"], ["U2.15", "U2.16"], 3.5, 10),
    ("XT30 -> fuse",         "BAT_CONN",  ["J2.2"], ["F1.1"], 5.9, 5),
    ("fuse -> charger BAT",  "BAT",       ["F1.2"], ["U2.13", "U2.14"], 5.9, 8),
    ("SYS pins -> L2",       "SYS",       ["U2.15", "U2.16"], ["L2.1"], 5.9, 8),
    ("L2 -> boost SW",       "BOOST_SW",  ["L2.2"], ["U4.4", "U4.5", "U4.6", "U4.7"], 5.9, 5),
    ("boost OUT -> eFuse",   "BOOST_OUT", ["U4.14", "U4.15", "U4.16"], ["U5.5"], 3.0, 10),
    ("eFuse -> Pi 5V pins",  "5V_OUT",    ["U5.6"], ["J5.2", "J5.4"], 3.0, 10),
    ("eFuse -> AUX 5V",      "5V_OUT",    ["U5.6"], ["J6.1"], 2.0, 15),
    ("Pi GND -> boost GND",  "GND",       ["J5.6", "J5.9", "J5.14", "J5.20", "J5.25", "J5.30", "J5.34", "J5.39"], ["U4.21"], 3.0, 6),
    ("boost GND -> XT30-",   "GND",       ["U4.21"], ["J2.1"], 5.9, 6),
]
masks = {}
def net_masks(net):
    if net not in masks:
        masks[net] = {l: np.any([raster(p) for p in D["copper"][net].get(l, [])] or [np.zeros(NX * NY, bool)], axis=0) for l in LAY}
    return masks[net]
res = []; ok_all = True; figs = []
for name, net, src, dst, I, lim in PATHS:
    M = net_masks(net); idx = {}; n = 0
    for l in LAY:
        ids = -np.ones(NX * NY, int); k = np.flatnonzero(M[l]); ids[k] = np.arange(n, n + len(k)); n += len(k); idx[l] = ids
    r, c, g = [], [], []
    for l in LAY:
        a = idx[l].reshape(NY, NX); gs = T[l] / RHO
        for u, v in ((a[:, :-1], a[:, 1:]), (a[:-1], a[1:])):
            k = (u >= 0) & (v >= 0); r.append(u[k]); c.append(v[k]); g.append(np.full(k.sum(), gs))
    barrels = [(x, y, 0.3) for nn, x, y in D["vias"] if nn == net] + [(p[2], p[3], 1.0) for p in D["pads"] if p[1] == net and p[5]]
    for x, y, d in barrels:
        cell = round(y / G) * NX + round(x / G); area = math.pi * (d * 1e-3 - 25e-6) * 25e-6; prev = None
        R2 = (X.ravel() - x) ** 2 + (Y.ravel() - y) ** 2 if d > .5 else None
        for l in LAY:
            q = idx[l][cell]
            if q < 0: continue
            if prev is not None: r.append([prev[0]]); c.append([q]); g.append([area / (RHO * (Z[l] - prev[1]))])
            prev = (q, Z[l])
    def nodes(names):
        s = []
        for p in D["pads"]:
            if p[0] in names:
                m = raster(p[6]); s += [q for l in (LAY if p[5] else p[4]) for q in idx[l][np.flatnonzero(m)] if q >= 0]
        return np.unique(s)
    S, K = nodes(src), nodes(dst)
    r, c, g = np.concatenate(r), np.concatenate(c), np.concatenate(g)
    # source / sink pads are equipotential (solder + lead)
    remap = np.arange(n); remap[S] = S[0]; remap[K] = K[0]; r2, c2 = remap[r], remap[c]
    A = sp.coo_matrix((np.r_[g, g, -g, -g], (np.r_[r2, c2, r2, c2], np.r_[r2, c2, c2, r2])), shape=(n, n)).tocsr()
    nc_, lab = sp.csgraph.connected_components(A, directed=False)
    if lab[S[0]] != lab[K[0]]:
        print("%-22s OPEN" % name); ok_all = False; continue
    keep = np.flatnonzero(lab == lab[S[0]]); keep = keep[keep != K[0]]
    b = np.zeros(n); b[S[0]] = I
    v = np.zeros(n); v[keep] = sl.spsolve(A[keep][:, keep].tocsc(), b[keep]); v = v[remap]
    Rm = v[S[0]] / I * 1e3
    jmax = 0; J = None
    for l in LAY:                                                   # current per mm width, smoothed over 0.5 mm
        a = idx[l].reshape(NY, NX); V = np.where(a >= 0, v[a], np.nan)
        dx = np.nan_to_num(np.diff(V, axis=1)) * T[l] / RHO / G; dy = np.nan_to_num(np.diff(V, axis=0)) * T[l] / RHO / G
        j = np.hypot(dx[:-1], dy[:, :-1]); inner = np.nan_to_num(j)
        if l == "F": J = inner
        from scipy.ndimage import uniform_filter
        jmax = max(jmax, uniform_filter(inner, 5).max() / (T[l] * 1e3))
    ok = Rm <= lim; ok_all &= ok
    res.append(dict(path=name, net=net, I=I, R_mohm=round(Rm, 2), drop_mV=round(Rm * I, 1), P_mW=round(Rm * I * I, 1), jmax_A_mm2=round(jmax, 0), limit_mohm=lim, ok=bool(ok)))
    print("%-22s %-9s %4.1f A  R %5.2f mOhm  drop %5.1f mV  P %5.0f mW  jmax %4.0f A/mm2  %s" % (name, net, I, Rm, Rm * I, Rm * I * I, jmax, "ok" if ok else "FAIL (> %g)" % lim))
json.dump(res, open(os.path.join(PRJ, "sim", "results", "pcb_ir.json"), "w"), indent=1)
bat = sum(r["drop_mV"] for r in res if r["path"] in ("XT30 -> fuse", "fuse -> charger BAT", "SYS pins -> L2", "L2 -> boost SW", "boost GND -> XT30-"))
print("battery path total %.0f mV at 5.9 A;  %s" % (bat, "ALL OK" if ok_all else "PROBLEMS"))
sys.exit(0 if ok_all else 1)
