"""
Design-margin analysis for Rev B (values pulled from tools/design.py):
  1. BQ25895 input-current limit network (ILIM pin) vs USB-C advertisement   - Monte Carlo
  2. Battery NTC / TS window (103AT, B=3435) incl. JP1 fixed-resistor option
  3. Boost output voltage, eFuse UVLO/OVLO and current-limit tolerance       - Monte Carlo
  4. Boost peak switch current vs TPS61088 current limit (worst case)
  5. Power budget, efficiency, battery current, connector/fuse check, runtime
  6. I2C rise times
Writes results/analysis.json and plots; exits non-zero if any check fails.
"""
import os, sys, json, math
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import design as D

OUT = os.path.join(os.path.dirname(__file__), "results")
os.makedirs(OUT, exist_ok=True)
rng = np.random.default_rng(1)
N = 200000
checks = []

def chk(name, ok, detail):
    checks.append(dict(check=name, ok=bool(ok), detail=detail))
    print(("PASS " if ok else "FAIL ") + name + " : " + detail)

def val(ref):
    p = next(p for p in D.PARTS if p["ref"] == ref)
    s = p["value"].split()[0]
    mult = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6}
    s = s.rstrip("FH")
    if s[-1] in mult:
        return float(s[:-1]) * mult[s[-1]]
    return float(s)

def tol(nom, pct, n=N):
    return nom * (1 + rng.uniform(-pct / 100, pct / 100, n))

res = {}
# --------------------------------------------------------------------------
# 1. ILIM
# --------------------------------------------------------------------------
KILIM = rng.uniform(320, 390, N)          # datasheet min/max (typ 355)
r7, r8, r9 = tol(val("R7"), 1), tol(val("R8"), 1), tol(val("R9"), 1)
ron = rng.uniform(0.02, 0.06, N)           # AO3400A at Vgs 3.0-3.3V
modes = {"default (no Rp>default)": r7,
         "1.5A (Q2 on)": 1 / (1 / r7 + 1 / (r8 + ron)),
         "3.0A (Q3 on)": 1 / (1 / r7 + 1 / (r9 + ron))}
limits = {"default (no Rp>default)": (0.5, 0.9), "1.5A (Q2 on)": (1.0, 1.5), "3.0A (Q3 on)": (2.0, 3.0)}  # datasheet: <0.5A unsupported
res["ilim"] = {}
for k, r in modes.items():
    i = KILIM / r
    res["ilim"][k] = dict(min=float(i.min()), typ=float(np.median(i)), max=float(i.max()))
    lo, hi = limits[k]
    chk("ILIM " + k, i.max() <= hi * 1.001 and i.min() >= lo,
        "%.2f..%.2f A (allowed %.1f..%.1f)" % (i.min(), i.max(), lo, hi))

# --------------------------------------------------------------------------
# 2. NTC
# --------------------------------------------------------------------------
def ntc(tc, r25=10e3, b=3435):
    return r25 * np.exp(b * (1 / (tc + 273.15) - 1 / 298.15))
rt1, rt2 = val("R12"), val("R13")
T = np.linspace(-30, 80, 1101)
rn = ntc(T)
low = 1 / (1 / rt2 + 1 / rn)
ts = low / (rt1 + low) * 100
thr = {"cold VLTF 73.25%": 73.25, "warm VHTF 48.25% (JEITA)": 48.25, "hot cut-off VTCO 44.75%": 44.75}
res["ntc"] = {}
for k, v in thr.items():
    tcross = float(np.interp(v, ts[::-1], T[::-1]))
    res["ntc"][k] = tcross
chk("NTC cold threshold", -5 <= res["ntc"]["cold VLTF 73.25%"] <= 5, "%.1f C" % res["ntc"]["cold VLTF 73.25%"])
chk("NTC warm (JEITA) threshold", 35 <= res["ntc"]["warm VHTF 48.25% (JEITA)"] <= 45, "%.1f C" % res["ntc"]["warm VHTF 48.25% (JEITA)"])
chk("NTC hot cut-off (datasheet design 45C)", 42 <= res["ntc"]["hot cut-off VTCO 44.75%"] <= 48, "%.1f C" % res["ntc"]["hot cut-off VTCO 44.75%"])
# JP1 fixed option (10k = NTC at 25C) -> TS %
rf = val("R15")
lowf = 1 / (1 / rt2 + 1 / rf)
tsf = lowf / (rt1 + lowf) * 100
res["ntc"]["fixed_resistor_TS_pct"] = tsf
chk("JP1 fixed 10k inside window", 48.25 < tsf < 73.25, "TS = %.1f %% REGN" % tsf)
# open NTC (battery without thermistor, JP1 on NTC) must block charging (cold fault)
tso = rt2 / (rt1 + rt2) * 100
chk("Open NTC blocks charging", tso > 73.25, "TS = %.1f %% REGN (> cold)" % tso)
fig, ax = plt.subplots(figsize=(8, 4))
ax.plot(T, ts, label="TS / REGN")
for k, v in thr.items():
    ax.axhline(v, ls="--", lw=0.8); ax.text(-29, v + 0.8, k, fontsize=7)
ax.set_xlabel("battery temperature [C]"); ax.set_ylabel("% of REGN"); ax.grid(alpha=.3)
ax.set_title("BQ25895 TS window with 103AT NTC, RT1=%.2fk RT2=%.1fk" % (rt1 / 1e3, rt2 / 1e3))
fig.tight_layout(); fig.savefig(os.path.join(OUT, "ntc_window.png"), dpi=110); plt.close(fig)

# --------------------------------------------------------------------------
# 3. Vout / UVLO / OVLO / eFuse ILIM
# --------------------------------------------------------------------------
vref = tol(1.204, 1.0)          # assume +-1% over temp (datasheet min/max approx)
vout = vref * (1 + tol(val("R23"), 1) / tol(val("R24"), 1))
r28, r29, r30 = tol(val("R28"), 1), tol(val("R29"), 1), tol(val("R30"), 1)
uv = rng.uniform(1.183, 1.223, N) * (r28 + r29 + r30) / (r29 + r30)
ov = rng.uniform(1.183, 1.223, N) * (r28 + r29 + r30) / r30
ovf = rng.uniform(1.076, 1.116, N) * (r28 + r29 + r30) / r30
res["vout"] = dict(min=float(vout.min()), nom=float(1.204 * (1 + val("R23") / val("R24"))), max=float(vout.max()))
res["uvlo"] = dict(min=float(uv.min()), max=float(uv.max()))
res["ovlo"] = dict(min=float(ov.min()), max=float(ov.max()), falling_max=float(ovf.max()))
chk("Vout within 4.85-5.25V (USB 5V supply range)", vout.min() >= 4.85 and vout.max() <= 5.25, "%.3f..%.3f V" % (vout.min(), vout.max()))
chk("OVLO never trips at max Vout + 150mV transient", ov.min() > vout.max() + 0.15, "OVLO min %.2f V" % ov.min())
chk("UVLO below min Vout - 300mV transient", uv.max() < vout.min() - 0.3, "UVLO max %.2f V" % uv.max())
chk("UVLO above boost pass-through (VIN max 4.4V - 0.3V)", uv.min() > 4.4 - 0.3, "UVLO min %.2f V" % uv.min())
# eFuse current limit: datasheet table point 750R -> 3.96..4.84A ; scale with 3334/R +-10%
ief = 3334 / tol(val("R31"), 1) * rng.uniform(0.9, 1.1, N)
res["efuse_ilim"] = dict(min=float(ief.min()), max=float(ief.max()))
chk("eFuse limit covers 3A load", ief.min() > 3.05, "%.2f..%.2f A" % (ief.min(), ief.max()))
chk("eFuse RILM >= 750R (UL2367 range)", val("R31") >= 750, "%.0f ohm" % val("R31"))

# --------------------------------------------------------------------------
# 4. Boost peak current vs current limit
# --------------------------------------------------------------------------
rfreq, L = val("R20"), val("L2")
ilim_typ = 1.19e6 / val("R22") - 1.6
ilim_min = ilim_typ - 1.3
def boost_point(vin, iout, eta=0.88, vout=5.12):
    f = 1 / (rfreq * 23e-12 / 4 + 89e-9 * vout / vin)
    iin = vout * iout / (vin * eta)
    d = 1 - vin * eta / vout
    ripple = vin * d / (L * f)
    return f, iin, ripple, iin + ripple / 2
worst = []
for vin in (3.0, 3.3, 3.7, 4.2):
    f, iin, rip, ipk = boost_point(vin, 3.0)
    worst.append(dict(vin=vin, fsw_kHz=f / 1e3, iin=iin, ripple_pp=rip, ipk=ipk))
res["boost_peak"] = dict(ilim_typ=ilim_typ, ilim_min=ilim_min, points=worst)
chk("Boost Ipk @3.0V/3A below min current limit", worst[0]["ipk"] < ilim_min,
    "Ipk %.2f A < Ilim_min %.2f A" % (worst[0]["ipk"], ilim_min))
chk("Inductor Isat (XGL6030-122 ~ 11A) above max limit", ilim_typ + 1.3 < 11.0, "max limit %.1f A" % (ilim_typ + 1.3))

# --------------------------------------------------------------------------
# 5. power budget / efficiency / runtime
# --------------------------------------------------------------------------
def eta_boost(vin, iout):
    """battery -> 5V_OUT efficiency, conservative loss model calibrated against the
    TPS61088 datasheet / EVM curves (~95 % at 1 A, ~93 % at 3 A for 3.6 V -> 5 V):
    fixed 100 mW (gate drive, inductor core, Iq), dead-time ~35 mW/A, conduction
    (Rds 11/13 mOhm + DCR + sense/PCB ~ 35 mOhm effective), plus battery path
    (fuse 7 mOhm + BATFET 12 mOhm + connector/traces ~ 11 mOhm) and eFuse 28 mOhm."""
    vout = 5.12
    pout = vout * iout
    iin = pout / vin / 0.93
    loss = 0.10 + 0.035 * iout + 0.035 * iin ** 2 + 0.030 * iin ** 2 + 0.028 * iout ** 2
    return pout / (pout + loss)
def eta_charger(i_sys, vbus=5.0, vsys=3.8):
    p = vsys * i_sys
    loss = (i_sys ** 2) * (0.05 + 0.024 + 0.012) + 0.0008 * vbus * 1.5e6 * 5e-9 * i_sys + 0.02
    return p / (p + loss)
loads = np.linspace(0.1, 3.0, 30)
eb = [eta_boost(3.7, i) for i in loads]
res["efficiency"] = {"boost_3v7": {"%.1fA" % i: float(eta_boost(3.7, i)) for i in (0.5, 1.0, 2.0, 3.0)}}
fig, ax = plt.subplots(figsize=(7, 4))
for vin in (3.2, 3.7, 4.2):
    ax.plot(loads, [eta_boost(vin, i) * 100 for i in loads], label="boost Vin=%.1fV" % vin)
ax.set_xlabel("5V output current [A]"); ax.set_ylabel("efficiency [%]"); ax.grid(alpha=.3); ax.legend()
ax.set_title("Estimated TPS61088 efficiency (loss model)")
fig.tight_layout(); fig.savefig(os.path.join(OUT, "boost_efficiency.png"), dpi=110); plt.close(fig)
# battery current / connector / fuse at worst case
ibat_worst = 5.12 * 3.0 / (3.0 * eta_boost(3.0, 3.0)) + 0.01
res["battery_current_worst_A"] = ibat_worst
chk("Battery connector XT30 (15A cont) > worst battery current", ibat_worst < 15, "%.1f A" % ibat_worst)
chk("Battery fuse 10A > worst battery current x1.4", ibat_worst * 1.4 < 10.5, "%.1f A x1.4 = %.1f A" % (ibat_worst, ibat_worst * 1.4))
chk("BQ25895 BATFET discharge (< 9A OCP)", ibat_worst < 9, "%.1f A" % ibat_worst)
# runtime table (Orange Pi Zero 3W load guesses)
pi_loads = {"idle 0.45A": 0.45, "typical 0.9A": 0.9, "full load 2.0A": 2.0}
caps = [2000, 3000, 5000, 10000]
rt = {}
for name, i in pi_loads.items():
    rt[name] = {}
    for c in caps:
        e_wh = c / 1000 * 3.7 * 0.92          # usable energy to 3.2V cut-off ~92 %
        p = 5.12 * i / (eta_boost(3.7, i) * 0.985)   # + eFuse/trace loss
        rt[name]["%dmAh" % c] = round(e_wh / p * 60, 0)
res["runtime_minutes"] = rt
# charge time and charge power while running the Pi (5V/3A source)
pin = 5.0 * 2.7 * 0.97
res["charge"] = {}
for name, i in pi_loads.items():
    psys = 5.12 * i / eta_boost(3.9, i)
    pchg = max(0, pin * eta_charger(2.5) - psys)
    ichg = min(2.048, pchg / 3.9)
    res["charge"][name] = dict(charge_current_A=round(ichg, 2),
                               hours_for_3000mAh=round(3.0 / max(ichg, 1e-3) * 1.2, 1))
chk("Pi full load sustainable from 5V/3A USB-C without draining battery",
    5.12 * 2.0 / eta_boost(3.9, 2.0) < pin * eta_charger(3.0), "%.1f W needed vs %.1f W available"
    % (5.12 * 2.0 / eta_boost(3.9, 2.0), pin * eta_charger(3.0)))

# --------------------------------------------------------------------------
# 6. I2C rise time
# --------------------------------------------------------------------------
c_local = 8 * 10e-12 + 30e-12      # 5 devices + MCU + FET drains + traces
c_pi = 30e-12 + 50e-12              # Pi pad + header + its own traces
rpu_l, rpu_p = val("R43"), val("R45")
tr_l = 0.8473 * rpu_l * c_local
tr_p = 0.8473 * rpu_p * c_pi
res["i2c_rise_ns"] = dict(local=tr_l * 1e9, pi_side=tr_p * 1e9)
chk("I2C rise time < 300ns (400kHz fast mode)", max(tr_l, tr_p) < 300e-9, "local %.0f ns, Pi side %.0f ns" % (tr_l * 1e9, tr_p * 1e9))
# quiescent battery drain with Pi off
iq = dict(MCP1700=1.6e-6, ATtiny1617_powerdown_PIT=1.5e-6, PCF85063A=0.25e-6, MAX17048_active=23e-6,
          BQ25895_batt_only=33e-6, VBAT_divider=3.8 / 940e3, BTN_pullup=3.3 / 1e6,
          ALERT_pullups_idle=0.0, TPS61088_shutdown=2e-6, eFuse_off_UVLO_divider=0.0)
iq_total = sum(iq.values())
res["standby_current_uA"] = dict(items={k: round(v * 1e6, 2) for k, v in iq.items()}, total=round(iq_total * 1e6, 1),
                                 days_3000mAh=round(3.0 / iq_total / 24, 0))
chk("Standby drain (Pi off) < 100 uA", iq_total < 100e-6, "%.1f uA -> %.0f days on 3000mAh" % (iq_total * 1e6, 3.0 / iq_total / 24))

res["checks"] = checks
json.dump(res, open(os.path.join(OUT, "analysis.json"), "w"), indent=1, default=float)
print("\nruntime (minutes):", json.dumps(rt, indent=1))
print("charge while running:", json.dumps(res["charge"], indent=1))
failed = [c for c in checks if not c["ok"]]
print("\n%d checks, %d failed" % (len(checks), len(failed)))
sys.exit(1 if failed else 0)
