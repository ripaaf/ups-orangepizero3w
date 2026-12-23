"""Plot scenario S1 of fw_sim (results/fwsim_s1.csv) -> results/fwsim_s1.png"""
import os, numpy as np, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
R = os.path.join(os.path.dirname(__file__), "results")
d = np.genfromtxt(os.path.join(R, "fwsim_s1.csv"), delimiter=",", names=True)
t = d["t_s"] / 60
names = ["OFF", "BOOTING", "RUNNING", "SHDN_REQ", "HALT_WAIT", "CYCLE_WAIT", "FAULT"]
fig, ax = plt.subplots(4, 1, figsize=(11, 9), sharex=True)
ax[0].plot(t, d["vbat"], label="VBAT [V]"); ax[0].axhline(3.3, ls="--", c="r", lw=.7); ax[0].set_ylabel("V")
ax0b = ax[0].twinx(); ax0b.plot(t, d["soc_pct"], c="tab:green", lw=.8); ax0b.set_ylabel("SoC %", color="tab:green")
ax[1].plot(t, d["ibat"], label="battery (+ = discharge)"); ax[1].plot(t, d["iin"], label="USB input"); ax[1].set_ylabel("A"); ax[1].legend(fontsize=8)
ax[2].step(t, d["state"], where="post"); ax[2].set_yticks(range(7)); ax[2].set_yticklabels(names, fontsize=7)
ax[3].step(t, d["usb"] + 2.4, where="post", label="USB present"); ax[3].step(t, d["out_on"] + 1.2, where="post", label="5V_OUT on")
ax[3].step(t, d["alive"], where="post", label="PI_ALIVE"); ax[3].set_yticks([]); ax[3].legend(fontsize=8, loc="upper right")
ax[3].set_xlabel("minutes")
for a in ax: a.grid(alpha=.3)
ax[0].set_title("Firmware system simulation S1: battery start -> USB 3A -> unplug -> low-battery shutdown -> USB 1.5A auto-restart")
fig.tight_layout(); fig.savefig(os.path.join(R, "fwsim_s1.png"), dpi=105)
