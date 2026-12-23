"""plot_geo.py geo.json [route.json] out.png  -- pads (and routed copper) per layer"""
import sys, json
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon
geo = json.load(open(sys.argv[1])); route = json.load(open(sys.argv[2])) if len(sys.argv) > 3 else None
lays = "FIB" if route else "FB"
fig, axs = plt.subplots(len(lays), 1, figsize=(22, 11.2 * len(lays)))
P = {"SYS": "#1f77b4", "BAT": "#d62728", "BAT_CONN": "#ff9896", "VBUS": "#9467bd", "VBUS_RAW": "#c5b0d5", "PMID": "#8c564b",
     "SW_CHG": "#e377c2", "BOOST_SW": "#bcbd22", "BOOST_OUT": "#2ca02c", "5V_OUT": "#ff7f0e", "GND": "#bbbbbb"}
for ax, L in zip(axs, lays):
    for p in geo["pads"]:
        if L not in p["side"]: continue
        n = p["net"].split("/")[-1]
        ax.add_patch(Polygon(p["poly"], color=P.get(n, "#17becf")))
        ax.text(p["x"], p["y"], p["ref"] + "." + p["num"], fontsize=5, ha="center", va="center")
    if route:
        for t in route["tracks"]:
            if t["l"] == L:
                ax.plot([t["x1"], t["x2"]], [t["y1"], t["y2"]], lw=t["w"] * 24, color=P.get(t["net"].split("/")[-1], "#17becf"), alpha=.6, solid_capstyle="round")
        for v in route["vias"]:
            ax.add_patch(plt.Circle((v["x"], v["y"]), v["d"] / 2, color="k", alpha=.35))
    ax.set_xlim(0, 65); ax.set_ylim(32, 0); ax.set_aspect("equal"); ax.set_title(L); ax.grid(alpha=.3); ax.set_xticks(range(0, 66, 2)); ax.set_yticks(range(0, 33, 2))
plt.tight_layout(); plt.savefig(sys.argv[-1], dpi=70)
