"""
ngspice simulations of the hot-plug / start-up paths:
  A. USB-C attach: STUSB4500L asserts VBUS_EN_SNK -> Q1 (STL9P3LLH6) gate network R3/R4/C5,
     inrush into the BQ25895 VBUS/PMID capacitors, source with 0.3 ohm cable.
  B. 5V_OUT turn-on through the TPS259470A (dV/dt = 2000/CdVdt[pF] V/ms) into the Pi.
  C. Brown-out check: USB unplugged at full load - SYS/BOOST_OUT never dip (online topology),
     modelled with BQ25895 supplement mode (BATFET) taking over within microseconds.
"""
import os, sys, json
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import design as D
import ngspice
OUT = os.path.join(os.path.dirname(__file__), "results")

def val(ref):
    p = next(p for p in D.PARTS if p["ref"] == ref)
    s = p["value"].split()[0].rstrip("FH")
    mult = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "k": 1e3, "M": 1e6}
    return float(s[:-1]) * mult[s[-1]] if s[-1] in mult else float(s)

summary = {}
# ---------------------------------------------------------------- A
net_a = f"""
* USB attach: PMOS VBUS switch
Vsrc src 0 PWL(0 0 50u 5.1)
Rcable src vraw 0.15
Lcable vraw0 vraw 0.5u
C1 vraw 0 3.3u
* STUSB4500L VBUS_EN_SNK: open drain, pulls low 2 ms after attach (tLOAD/debounce)
Sen en 0 ctl 0 swod
.model swod sw vt=0.5 vh=0.1 ron=130 roff=1e9
Vctl ctl 0 PWL(0 0 2m 0 2.001m 1)
R3 vraw gate {val('R3')}
R4 gate en {val('R4')}
C5 vraw gate {val('C5')}
* STL9P3LLH6 approximation: Vth -1.3V, Rds(on) ~ 20 mOhm @ -4.5V, Ciss ~ 1.6nF, Crss ~ 0.2nF
M1 vbus gate vraw vraw pch L=1u W=1u
.model pch pmos level=1 vto=-1.3 kp=16 lambda=0.01 cgso=1.4n cgdo=0.2n
D1 vbus vraw dbody
.model dbody d is=1e-12 rs=0.02
* BQ25895 input: 1uF VBUS + 2x10uF PMID (effective 12uF) + R2/DISCH open
C6 vbus 0 1u
Rpm vbus pmid 0.02
Cpmid pmid 0 12u
* charger draws nothing for the first 100ms (VBUS qualification), then 2.5A
Ichg pmid 0 PWL(0 0 40m 0 40.1m 2.5)
.tran 2u 60m 0 2u
.end
"""
r = ngspice.run(net_a)
t = r["time"]; vg = r["vraw"] - r["gate"]; ib = (r["src"] - r["vraw"]) / 0.15
summary["usb_attach"] = dict(vgs_on=float(vg[-1]), vbus_final=float(r["vbus"][-1]),
                             inrush_peak_A=float(np.max(ib[(t > 1.9e-3) & (t < 20e-3)])),
                             vbus_rise_10_90_us=float((t[np.argmax(r["vbus"] > 0.9 * 5.1)] - t[np.argmax((r["vbus"] > 0.5) & (t > 2e-3))]) * 1e6),
                             vbus_before_enable=float(r["vbus"][np.argmin(abs(t - 1.9e-3))]))
fig, ax = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
ax[0].plot(t * 1e3, r["vraw"], label="VBUS_RAW"); ax[0].plot(t * 1e3, r["vbus"], label="VBUS (switched)")
ax[0].plot(t * 1e3, vg, label="Vsg Q1"); ax[0].legend(); ax[0].set_ylabel("V"); ax[0].grid(alpha=.3)
ax[1].plot(t * 1e3, ib); ax[1].set_ylabel("source current [A]"); ax[1].set_xlabel("ms"); ax[1].grid(alpha=.3)
ax[0].set_title("USB-C attach: STUSB4500L enables Q1 at 2 ms, charger starts at 40 ms")
fig.tight_layout(); fig.savefig(os.path.join(OUT, "usb_attach.png"), dpi=110); plt.close(fig)

# ---------------------------------------------------------------- B
sr = 2000 / (val("C32") * 1e12) * 1e3          # V/s
net_b = f"""
* TPS259470A soft start into Orange Pi load
Vin in 0 5.12
Ren en 0 1
* output follows a ramp of SR V/s (dVdt controlled gate), limited by current limit 3.67A (active)
Vramp ramp 0 PWL(0 0 1m 0 {1e-3 + 5.12 / sr} 5.12)
Bctl g 0 V = min(V(ramp), V(in))
* pass element: behavioural current source keeps V(out) tracking V(g) with 28 mOhm on-resistance
Bpass in out I = min(3.67, max(0, (V(g) - V(out)) * 50 + (V(in) - V(out)) / 0.028 * (V(g) >= V(in) - 0.01 ? 1 : 0)))
Cout out 0 {2 * 12e-6 + 0.1e-6}
* Orange Pi: 100uF input capacitance + PMIC: resistive 0.2A until 4.3V, then 1.0A boot current
Cpi out 0 100u
Bpi out 0 I = V(out) > 4.3 ? 1.0 : V(out) / 25
.tran 5u 40m 0 5u
.end
"""
r = ngspice.run(net_b)
t = r["time"]; iin = -r["vin#branch"]
summary["efuse_softstart"] = dict(slew_V_per_ms=sr / 1e3, rise_time_ms=float((t[np.argmax(r["out"] > 0.95 * 5.12)] - 1e-3) * 1e3),
                                  inrush_peak_A=float(iin.max()), current_limit_hit=bool(iin.max() > 3.6))
fig, ax = plt.subplots(2, 1, figsize=(9, 5.5), sharex=True)
ax[0].plot(t * 1e3, r["out"]); ax[0].set_ylabel("5V_OUT [V]"); ax[0].grid(alpha=.3)
ax[1].plot(t * 1e3, iin); ax[1].set_ylabel("eFuse current [A]"); ax[1].set_xlabel("ms"); ax[1].grid(alpha=.3)
ax[0].set_title("eFuse turn-on into Orange Pi (Cdvdt = %.1f nF -> %.2f V/ms)" % (val("C32") * 1e9, sr / 1e3))
fig.tight_layout(); fig.savefig(os.path.join(OUT, "efuse_softstart.png"), dpi=110); plt.close(fig)

# ---------------------------------------------------------------- C
net_c = """
* USB unplug at full Pi load: SYS node held by BATFET (ideal-diode-like supplement mode)
Vbat batt 0 3.7
Rbat batt bat 0.06
* charger buck output: regulates SYS to max(VBAT+0.15... ) -> model as 3.85V source behind 20mOhm, removed at 5ms
Vbuck buck 0 PWL(0 3.85 5m 3.85 5.0001m 0)
Sbuck buck sysn ctl 0 swb
.model swb sw vt=0.5 vh=0.1 ron=0.02 roff=1e7
Vctl ctl 0 PWL(0 1 5m 1 5.0001m 0)
* BATFET: supplement mode turns on when SYS < VBAT - 30mV (response ~ 1us)
Bbfet bat sysn I = V(bat) - V(sysn) > 0.03 ? (V(bat) - V(sysn) - 0.03) / 0.012 : 0
Csys sysn 0 64u
* boost as constant-power load 5.12V * 2.0A / 0.92
Bload sysn 0 I = 11.1 / max(V(sysn), 2.5)
.tran 1u 10m 0 1u
.end
"""
r = ngspice.run(net_c)
t = r["time"]; m = t > 4.9e-3
summary["usb_unplug_full_load"] = dict(sys_min_V=float(r["sysn"][m].min()), sys_before=float(r["sysn"][t < 4.9e-3][-1]),
                                       note="SYS stays above the TPS61088 UVLO (2.4V) and above 3.3V -> no 5V dropout")
fig, ax = plt.subplots(figsize=(9, 3.5))
ax.plot(t * 1e3, r["sysn"]); ax.set_ylabel("SYS [V]"); ax.set_xlabel("ms"); ax.grid(alpha=.3)
ax.set_title("USB unplugged at 5 ms with the Pi at 2A: SYS hand-over to battery")
fig.tight_layout(); fig.savefig(os.path.join(OUT, "usb_unplug.png"), dpi=110); plt.close(fig)

json.dump(summary, open(os.path.join(OUT, "power_paths.json"), "w"), indent=1)
print(json.dumps(summary, indent=1))
ok = (summary["usb_attach"]["vgs_on"] > 4.0 and summary["usb_attach"]["inrush_peak_A"] < 3.0 and summary["usb_attach"]["vbus_before_enable"] < 0.5
      and summary["efuse_softstart"]["inrush_peak_A"] < 3.67 and summary["usb_unplug_full_load"]["sys_min_V"] > 3.3)
print("ALL OK" if ok else "CHECK FAILED")
sys.exit(0 if ok else 1)
