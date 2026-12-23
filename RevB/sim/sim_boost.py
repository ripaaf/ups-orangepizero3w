"""
TPS61088 boost (SYS -> BOOST_OUT) - cycle-by-cycle switching simulation in ngspice
plus the datasheet small-signal loop model (SLVSCM8 eq. 13-20).

Controller model (datasheet section 8.3 / 9.2.2.7):
  * peak-current mode with constant off-time:  toff = Rfreq*Cfreq/4 * Vin/Vout + tdelay
  * equivalent current-sense resistance Rsense = 0.08 ohm  (Ipk = Vcomp / Rsense)
  * transconductance error amp Gea = 190 uA/V, Rea = 10 Mohm (assumed), VREF = 1.204 V
  * soft start: Iss = 5 uA into Css
  * forced PWM (MODE = GND): synchronous rectifier, negative inductor current allowed
  * cycle-by-cycle limit at ILIM = 1.19e6/R - 1.6 (A)
Component values are read from tools/design.py so the simulation always matches the schematic.
"""
import sys, os, math, json
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import design as D
import ngspice

OUT = os.path.join(os.path.dirname(__file__), "results")
os.makedirs(OUT, exist_ok=True)

def val(ref):
    p = next(p for p in D.PARTS if p["ref"] == ref)
    s = p["value"].split()[0].replace("u", "e-6").replace("n", "e-9").replace("p", "e-12")
    s = s.replace("k", "e3").replace("M", "e6").replace("F", "").replace("H", "")
    return float(s)

R_FREQ, R_ILIM, R_FB1, R_FB2 = val("R20"), val("R22"), val("R23"), val("R24")
R_C, C_C, C_SS = val("R25"), val("C24"), val("C23")
L = val("L2")
VREF, GEA, REA, RSENSE, CFREQ, TDLY = 1.204, 190e-6, 10e6, 0.08, 23e-12, 89e-9
ILIM = 1.19e6 / R_ILIM - 1.6
# effective ceramic capacitance at 5 V bias (22uF 10V 1206 X5R ~ 55 % left)
C_OUT_EACH, N_OUT = 12e-6, 4
C_LOAD_SIDE = 2 * 12e-6 + 100e-6      # 2x22uF on 5V_OUT + typical SBC input capacitance
VOUT_NOM = VREF * (1 + R_FB1 / R_FB2)

def toff(vin, vout):
    return R_FREQ * CFREQ / 4 * vin / vout + TDLY

def fsw(vin, vout):
    return 1 / (R_FREQ * CFREQ / 4 + TDLY * vout / vin)

def netlist(vin, rsrc, i_lo, i_hi, t_step_up, t_step_dn, tstop, startup=False, tstep=5e-9, save=None):
    t_off = toff(vin, VOUT_NOM)
    ic_out = 0 if startup else VOUT_NOM
    ic_comp = 0 if startup else (i_lo * VOUT_NOM / vin / 0.9) * RSENSE
    vss_ic = 0 if startup else 2.0
    return f"""
* TPS61088 boost switching model
Vbat bat 0 DC {vin}
Rsrc bat sys {rsrc}
Cin sys 0 44u
Lb sys lx {L} IC={0 if startup else i_lo*VOUT_NOM/vin/0.9}
Rdcr lx sw 0.004
* low-side and synchronous switches (q = 1 -> low side on)
Slo sw 0 q 0 swmod
Shi sw out qn 0 swmod
.model swmod sw vt=0.5 vh=0.05 ron=0.012 roff=1e6
Dbody sw out dmod
.model dmod d is=1e-9 n=1.2 rs=0.02
Bqn qn 0 V = 1 - V(q)
* output capacitors (BOOST_OUT) with ESR, eFuse 28 mOhm, load side caps
Cout1 out c1 {C_OUT_EACH*N_OUT} IC={ic_out}
Resr c1 0 {0.003/N_OUT}
Refuse out vo 0.028
Cld vo c2 {C_LOAD_SIDE} IC={ic_out}
Resr2 c2 0 0.01
Iload vo 0 PWL(0 {i_lo} {t_step_up} {i_lo} {t_step_up+1e-6} {i_hi} {t_step_dn} {i_hi} {t_step_dn+1e-6} {i_lo})
* feedback divider
Rfb1 out fb {R_FB1}
Rfb2 fb 0 {R_FB2}
* soft start: 5uA into Css, reference = min(VREF, Vss)
Iss 0 ss DC 5u
Css ss 0 {C_SS} IC={vss_ic}
Dss ss ssclamp dmod
Vssc ssclamp 0 3
Bref ref 0 V = min({VREF}, V(ss))
* transconductance error amplifier with output clamp
Gea 0 comp ref fb {GEA}
Rea comp 0 {REA}
Rc comp cz {R_C}
Cc cz 0 {C_C} IC={ic_comp}
Dcl comp clh dmod
Vclh clh 0 {min(ILIM, 12)*RSENSE + 0.05}
Dcl2 0 comp dmod
* current sense and peak comparator (Ipk = Vcomp / Rsense, limited to ILIM)
Bisn isn 0 V = I(Vsense)*{RSENSE}
Vsense sys sys2 0
Bpeak pk 0 V = V(isn) >= min(V(comp), {ILIM*RSENSE}) ? 1 : 0
* constant off-time timer: ramps 1 V/us while off, reset while on
Btmr 0 tmr I = V(q) > 0.5 ? -V(tmr)*1e-1 : 1e-3
Ctmr tmr 0 1n IC=0
Bdone done 0 V = V(tmr) >= {t_off*1e6} ? 1 : 0
* SR latch: set by timer done, reset by peak comparator (reset dominant)
Bq qraw 0 V = (V(pk) > 0.5) ? 0 : ((V(done) > 0.5) ? 1 : ((V(qd) > 0.5) ? 1 : 0))
Rqd qraw qd 1
Cqd qd 0 2p
Rq qraw q 1
Cq q 0 1p
.options method=gear reltol=1e-4 abstol=1e-9 vntol=1e-5 itl4=200
{'.save ' + ' '.join(save) if save else ''}
.tran {tstep} {tstop} 0 {min(tstep, 20e-9)} uic
.end
""".replace("Lb sys lx", "Lb sys2 lx")

def run_transient(vin, i_lo, i_hi, tag, rsrc=0.03):
    t1, t2, t3 = 0.4e-3, 1.2e-3, 2.0e-3
    r = ngspice.run(netlist(vin, rsrc, i_lo, i_hi, t1, t2, t3))
    t = r["time"]; vo = r["vo"]; il = -r["vsense#branch"] if "vsense#branch" in r else None
    return dict(t=t, vo=vo, out=r["out"], il=r.get("vsense#branch"), comp=r["comp"], t1=t1, t2=t2, vin=vin, tag=tag)

def metrics(res):
    t, v = res["t"], res["vo"]
    def window(a, b):
        m = (t >= a) & (t < b); return v[m]
    pre = window(res["t1"] - 0.1e-3, res["t1"])
    step = window(res["t1"], res["t1"] + 0.3e-3)
    post = window(res["t2"] - 0.1e-3, res["t2"])
    rel = window(res["t2"], res["t2"] + 0.3e-3)
    il = res["il"]
    m = (t > res["t2"] - 0.05e-3) & (t < res["t2"])
    return dict(vin=res["vin"], v_pre=float(pre.mean()), ripple_pp_mV=float((post.max() - post.min()) * 1e3),
                undershoot_mV=float((pre.mean() - step.min()) * 1e3), overshoot_mV=float((rel.max() - post.mean()) * 1e3),
                v_loaded=float(post.mean()), il_peak=float(np.max(np.abs(il[m]))) if il is not None else None)

def loop_gain(vin, iout, f):
    """datasheet eq. 13-17: power stage (COT peak current) x compensator"""
    vout = VOUT_NOM
    d = 1 - vin / vout
    ro = vout / iout
    co = C_OUT_EACH * N_OUT + C_LOAD_SIDE
    resr = 0.003 / N_OUT
    s = 2j * np.pi * f
    f_rhpz = ro * (1 - d) ** 2 / (2 * np.pi * L)
    f_esrz = 1 / (2 * np.pi * resr * co)
    f_p = 2 / (2 * np.pi * ro * co)
    gps = ro * (1 - d) / (2 * RSENSE) * (1 + s / (2 * np.pi * f_esrz)) * (1 - s / (2 * np.pi * f_rhpz)) / (1 + s / (2 * np.pi * f_p))
    zc = R_C + 1 / (s * C_C)
    zea = 1 / (1 / REA + 1 / zc)
    gc = GEA * zea * VREF / vout
    return gps * gc, f_rhpz

def margins(vin, iout):
    f = np.logspace(1, 6.5, 4000)
    g, frhpz = loop_gain(vin, iout, f)
    mag = 20 * np.log10(np.abs(g)); ph = np.degrees(np.unwrap(np.angle(g)))
    i = np.where(np.diff(np.sign(mag)))[0][0]
    fc = f[i]; pm = 180 + ph[i]
    j = np.where(ph < -180)[0]
    gm = -mag[j[0]] if len(j) else float("inf")
    return dict(vin=vin, iout=iout, fc_kHz=fc / 1e3, pm_deg=pm, gm_dB=gm, frhpz_kHz=frhpz / 1e3,
                fsw_kHz=fsw(vin, VOUT_NOM) / 1e3), f, mag, ph

def main():
    summary = {"VOUT_NOM": VOUT_NOM, "ILIM_typ": ILIM, "ILIM_min": ILIM - 1.3,
               "fsw_kHz": {v: fsw(v, VOUT_NOM) / 1e3 for v in (3.0, 3.6, 4.2)}}
    # ---------------- loop gain (bode) ----------------
    fig, ax = plt.subplots(2, 1, figsize=(9, 7), sharex=True)
    lm = []
    for vin in (3.0, 3.7, 4.2):
        for iout in (0.3, 1.5, 3.0):
            m, f, mag, ph = margins(vin, iout)
            lm.append(m)
            if iout in (0.3, 3.0):
                ax[0].semilogx(f, mag, label=f"Vin={vin}V Iout={iout}A")
                ax[1].semilogx(f, ph + 180)
    ax[0].axhline(0, color="k", lw=0.5); ax[1].axhline(45, color="r", lw=0.5, ls="--")
    ax[0].set_ylabel("Loop gain [dB]"); ax[1].set_ylabel("Phase margin curve [deg]"); ax[1].set_xlabel("Hz")
    ax[0].legend(fontsize=7); ax[0].grid(True, which="both", alpha=.3); ax[1].grid(True, which="both", alpha=.3)
    ax[0].set_title("TPS61088 loop gain (datasheet model), Rc=%.0fk Cc=%.1fnF" % (R_C / 1e3, C_C * 1e9))
    fig.tight_layout(); fig.savefig(os.path.join(OUT, "boost_loop_bode.png"), dpi=110); plt.close(fig)
    summary["loop"] = lm
    # ---------------- switching transients ----------------
    fig, ax = plt.subplots(3, 1, figsize=(10, 9))
    tr = []
    for vin in (3.0, 3.7, 4.2):
        res = run_transient(vin, 0.3, 3.0, "step")
        m = metrics(res); tr.append(m)
        t = res["t"] * 1e3
        ax[0].plot(t, res["vo"], lw=0.7, label=f"Vin={vin}V")
        if vin == 3.0:
            ax[1].plot(t, res["il"], lw=0.3, color="tab:orange")
            ax[2].plot(t, res["comp"], lw=0.7)
    ax[0].set_ylabel("5V_OUT [V]"); ax[0].legend(); ax[0].set_title("Load step 0.3A -> 3.0A -> 0.3A (switching model)")
    ax[1].set_ylabel("I(L2) @3.0V [A]"); ax[2].set_ylabel("COMP [V]"); ax[2].set_xlabel("ms")
    for a in ax: a.grid(alpha=.3)
    fig.tight_layout(); fig.savefig(os.path.join(OUT, "boost_load_step.png"), dpi=110); plt.close(fig)
    summary["transient"] = tr
    # zoomed steady-state waveform for ripple
    res = run_transient(3.7, 2.0, 2.0, "ss")
    t = res["t"]; m = (t > 1.9e-3) & (t < 1.9e-3 + 8e-6)
    fig, ax = plt.subplots(2, 1, figsize=(9, 5), sharex=True)
    ax[0].plot((t[m] - t[m][0]) * 1e6, res["out"][m]); ax[0].set_ylabel("BOOST_OUT [V]")
    ax[1].plot((t[m] - t[m][0]) * 1e6, res["il"][m], color="tab:orange"); ax[1].set_ylabel("I(L2) [A]"); ax[1].set_xlabel("us")
    ax[0].set_title("Steady state 3.7V -> 5.12V @ 2A")
    for a in ax: a.grid(alpha=.3)
    fig.tight_layout(); fig.savefig(os.path.join(OUT, "boost_steady_state.png"), dpi=110); plt.close(fig)
    period = np.diff(t[m][np.where(np.diff((res["il"][m] < np.median(res["il"][m])).astype(int)) == 1)[0]])
    summary["steady_3v7_2A"] = dict(ripple_mV=float((res["out"][m].max() - res["out"][m].min()) * 1e3),
                                    il_pp=float(np.ptp(res["il"][m])),
                                    f_meas_kHz=float(1 / np.mean(period) / 1e3) if len(period) else None)
    # ---------------- startup (datasheet soft-start equation) ----------------
    # The cycle-by-cycle model does not converge from 0 V (pass-through diode +
    # clamped COMP), so start-up uses the datasheet relation t_ss = Css*VREF/Iss:
    # the reference ramps 0 -> 1.204 V; BOOST_OUT = max(Vin - 0.3 V diode, Vref*k).
    css = val("C23"); tss = css * 1.204 / 5e-6
    tt = np.linspace(0, 40e-3, 4001); vin = 3.7; k = VOUT_NOM / 1.204
    vref = np.clip(tt / tss, 0, 1) * 1.204
    vb = np.maximum(vin - 0.3, vref * k)
    uvlo = 4.52; t_uv = float(tt[np.argmax(vb >= uvlo)])
    sr = 2000 / (val("C32") * 1e12) * 1e3
    v5 = np.clip((tt - t_uv) * sr, 0, None); v5 = np.minimum(v5, vb)
    fig, ax = plt.subplots(1, 1, figsize=(9, 4))
    ax.plot(tt * 1e3, vb, label="BOOST_OUT"); ax.plot(tt * 1e3, v5, label="5V_OUT (after eFuse)")
    ax.axhline(uvlo, ls="--", lw=0.7, color="gray"); ax.text(0.5, uvlo + 0.05, "eFuse UVLO 4.52 V", fontsize=8)
    ax.set_xlabel("ms"); ax.set_ylabel("V"); ax.legend(); ax.grid(alpha=.3)
    ax.set_title("Power-on: boost soft-start (Css=%.0f nF, %.1f ms) then eFuse dV/dt (%.2f V/ms)" % (css * 1e9, tss * 1e3, sr / 1e3))
    fig.tight_layout(); fig.savefig(os.path.join(OUT, "boost_startup.png"), dpi=110); plt.close(fig)
    summary["startup"] = dict(boost_softstart_ms=tss * 1e3, efuse_enable_ms=t_uv * 1e3,
                              t_5v_95pct_ms=float(tt[np.argmax(v5 >= 0.95 * VOUT_NOM)] * 1e3))
    json.dump(summary, open(os.path.join(OUT, "boost_summary.json"), "w"), indent=1, default=float)
    print(json.dumps(summary, indent=1, default=float))

if __name__ == "__main__":
    main()
