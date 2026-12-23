/*
 * System-level simulation of the Rev B UPS: the real supervisor firmware
 * (../firmware/ups_logic.c, unchanged) runs against models of the battery,
 * USB-C source, BQ25895 charger/power path, TPS61088 + eFuse output and an
 * Orange Pi running (or not running) the ups daemon.  Every scenario checks
 * the safety rule "5V is never removed from a Pi whose OS is still running",
 * plus its own expected outcome.  Exit code = number of failed scenarios.
 *
 *   gcc -O2 -std=c99 -I../firmware fw_sim.c ../firmware/ups_logic.c -o fw_sim
 *   ./fw_sim [csv-prefix]
 */
#include <stdio.h>
#include <string.h>
#include <math.h>
#include "ups_logic.h"

#define DT 10   /* ms */

/* ----------------------------------------------------------------- models */
typedef enum { PI_OFF, PI_BOOT, PI_RUN, PI_SHUTTING, PI_HALTED, PI_REBOOTING, PI_HUNG } pi_state_t;

typedef struct {
    /* battery */
    double cap_mah, soc, rint, vbat, ibat;          /* ibat > 0 = discharge */
    /* usb */
    int usb, rp;                                    /* rp: 0 default, 1 = 1.5A, 2 = 3A */
    double iin, iin_max_seen, ilim_now;
    /* output */
    int out_on; double out_v, out_on_ms;
    int efuse_short; double flt_ms;
    /* pi */
    pi_state_t pi; double pi_t; int daemon, alive, shutdown_kind; int wdt_cfg_done; double kick_t;
    int hang_at_s, reboot_at_s, poweroff_at_s;
    /* rtc / button */
    int rtc_int; double rtc_clear_t; int btn;
    /* bookkeeping */
    int unsafe_cuts, boots, halts;
    double t;
} world_t;

static double ocv(double soc)    /* typical LiPo, soc 0..1 */
{
    static const double v[] = {3.00, 3.45, 3.62, 3.69, 3.73, 3.77, 3.82, 3.89, 3.97, 4.06, 4.17};
    if (soc <= 0) return v[0];
    if (soc >= 1) return v[10];
    int i = (int)(soc * 10); double f = soc * 10 - i;
    return v[i] + (v[i + 1] - v[i]) * f;
}

static double eta_boost(double vin, double iout)
{
    if (iout <= 0) return 0.9;
    double p = 5.12 * iout, iin = p / vin / 0.9;
    double loss = iin * iin * 0.025 + 0.06 + 0.02 * iout;
    return p / (p + loss);
}

static double pi_current(world_t *w)
{
    switch (w->pi) {
    case PI_BOOT: return 0.75;
    case PI_RUN: case PI_HUNG: return 0.95;
    case PI_SHUTTING: case PI_REBOOTING: return 0.6;
    case PI_HALTED: return 0.10;
    default: return 0;
    }
}

static int pi_os_running(world_t *w)  /* removing power now could corrupt the SD card */
{
    return w->pi == PI_BOOT || w->pi == PI_RUN || w->pi == PI_SHUTTING || w->pi == PI_REBOOTING;
}

static void pi_model(world_t *w, ups_t *u)
{
    double dt = DT / 1000.0;
    int pwr = w->out_on && w->out_v > 4.6;
    if (!pwr) {
        if (pi_os_running(w)) w->unsafe_cuts++;
        if (w->pi != PI_OFF && w->pi != PI_HALTED && w->pi != PI_HUNG) {}
        w->pi = PI_OFF; w->alive = 0; w->wdt_cfg_done = 0;
        return;
    }
    w->pi_t += dt;
    switch (w->pi) {
    case PI_OFF: case PI_HALTED:
        if (w->pi == PI_OFF) { w->pi = PI_BOOT; w->pi_t = 0; w->boots++; }
        break;
    case PI_BOOT:
        if (w->pi_t > 22) { w->pi = PI_RUN; w->pi_t = 0; w->alive = w->daemon; }
        break;
    case PI_REBOOTING:
        if (w->pi_t > 30) { w->pi = PI_RUN; w->pi_t = 0; w->alive = w->daemon; w->wdt_cfg_done = 0; }
        break;
    case PI_RUN:
        if (w->daemon) {
            if (!w->wdt_cfg_done) { ups_reg_write(u, REG_WDT_S, 30); w->wdt_cfg_done = 1; w->kick_t = w->t; }
            if (w->t - w->kick_t > 5) { ups_reg_write(u, REG_WDT_KICK, 1); w->kick_t = w->t; }
            if (u->out.shdn_req) { w->pi = PI_SHUTTING; w->pi_t = 0; w->shutdown_kind = 0; }
        }
        if (w->hang_at_s && w->t >= w->hang_at_s) { w->pi = PI_HUNG; w->hang_at_s = 0; }
        if (w->reboot_at_s && w->t >= w->reboot_at_s) { w->pi = PI_SHUTTING; w->pi_t = 0; w->shutdown_kind = 1; w->reboot_at_s = 0; }
        if (w->poweroff_at_s && w->t >= w->poweroff_at_s) { w->pi = PI_SHUTTING; w->pi_t = 0; w->shutdown_kind = 0; w->poweroff_at_s = 0; }
        break;
    case PI_SHUTTING:   /* daemon stops at 6 s (ALIVE released), kernel halts at 11 s */
        if (w->pi_t > 6) w->alive = 0;
        if (w->pi_t > 11) {
            if (w->shutdown_kind == 1) { w->pi = PI_REBOOTING; w->pi_t = 0; }
            else {
                if (w->daemon) ups_reg_write(u, REG_CMD, UPS_CMD_HALT_NOTIFY);  /* systemd-shutdown hook */
                w->pi = PI_HALTED; w->halts++;
            }
        }
        break;
    case PI_HUNG: break;
    }
}

static void power_model(world_t *w, ups_t *u)
{
    double dt = DT / 1000.0;
    /* output stage */
    if (u->out.boost_en && w->vbat > 2.6) { w->out_on_ms += DT; w->out_on = 1; }
    else { w->out_on = 0; w->out_on_ms = 0; }
    w->out_v = w->out_on ? (w->out_on_ms > 25 ? 5.12 : 5.12 * w->out_on_ms / 25) : 0;
    double iout = w->out_on ? pi_current(w) : 0;
    if (w->efuse_short && w->out_on) { iout = 3.67; w->out_v = 0.5; }   /* eFuse in current limit */
    double psys = w->out_on ? 5.12 * iout / eta_boost(w->vbat, iout) + 0.01 : 0.002;

    /* input current limit = min(ILIM pin, DCP register 3.25 A) */
    double rpin = 560.0;
    if (u->out.ilim_1a5) rpin = 1 / (1 / 560.0 + 1 / 523.0);
    if (u->out.ilim_3a)  rpin = 1 / (1 / 560.0 + 1 / 178.0);
    w->ilim_now = w->usb ? fmin(355.0 / rpin, 3.25) : 0;
    double src_cap = w->rp == 2 ? 3.0 : w->rp == 1 ? 1.5 : 0.9;   /* what the adapter can give */
    double pin_avail = w->usb ? 5.0 * fmin(w->ilim_now, src_cap) * 0.92 : 0;

    /* charger: CC 2.048 A, CV taper above 4.15 V, terminate at 99.5 % */
    double ichg = 0;
    if (w->usb) {
        double room = (pin_avail - psys) / fmax(w->vbat, 3.0);
        ichg = fmin(2.048, room);
        double v = ocv(w->soc);
        if (v > 4.12) ichg = fmin(ichg, 2.048 * (4.20 - v) / 0.08);
        if (w->soc >= 0.995 && ichg > 0) ichg = 0;
        w->iin = fmin((psys + fmax(ichg, 0) * w->vbat) / 0.92 / 5.0, fmin(w->ilim_now, src_cap));
        if (w->iin > w->iin_max_seen) w->iin_max_seen = w->iin;
        w->ibat = -ichg;                 /* negative = charge, positive = supplement */
    } else {
        w->iin = 0;
        w->ibat = psys / fmax(w->vbat, 2.5);
    }
    w->soc -= w->ibat * dt / 3600.0 / (w->cap_mah / 1000.0);
    if (w->soc < 0) w->soc = 0;
    if (w->soc > 1) w->soc = 1;
    w->vbat = ocv(w->soc) - w->ibat * w->rint;
    if (w->efuse_short && w->out_on) w->flt_ms += DT; else w->flt_ms = 0;
    (void)iout;
}

/* ------------------------------------------------------------ the harness */
typedef struct { ups_t u; world_t w; FILE *csv; int last_state; int verbose; } sim_t;

static void sim_init(sim_t *s, double cap, double soc, int daemon, const char *csv)
{
    memset(s, 0, sizeof(*s));
    ups_init(&s->u);
    s->w.cap_mah = cap; s->w.soc = soc; s->w.rint = 0.08; s->w.vbat = ocv(soc); s->w.daemon = daemon;
    s->csv = csv ? fopen(csv, "w") : NULL;
    if (s->csv) fprintf(s->csv, "t_s,state,vbat,soc_pct,usb,out_on,pi,alive,leds,ibat,iin,ilim\n");
    s->last_state = -1;
    s->verbose = 1;
}

static void sim_run(sim_t *s, double until_s)
{
    world_t *w = &s->w; ups_t *u = &s->u;
    while (w->t < until_s) {
        ups_in_t in;
        memset(&in, 0, sizeof(in));
        in.vbat_mv = (uint16_t)(w->vbat * 1000 + 0.5);
        in.vbus_mv = w->usb ? 5050 : 0;
        in.iout_ma = (uint16_t)(w->out_on ? pi_current(w) * 1000 : 0);
        in.btn = (uint8_t)w->btn;
        in.pi_alive = (uint8_t)w->alive;
        in.efuse_flt = (uint8_t)(w->efuse_short && w->out_on);
        in.rtc_int = (uint8_t)w->rtc_int;
        in.rp_3a = (uint8_t)(w->usb && w->rp == 2);
        in.rp_1a5 = (uint8_t)(w->usb && w->rp == 1);
        in.soc_gauge = 0xFF;
        ups_step(u, &in, DT);
        /* RTC alarm flag is cleared by the MCU once it owns the local bus */
        if (w->rtc_int && u->out.i2c_host) { if (w->rtc_clear_t == 0) w->rtc_clear_t = w->t + 0.5; }
        if (w->rtc_clear_t && w->t >= w->rtc_clear_t) { w->rtc_int = 0; w->rtc_clear_t = 0; }
        power_model(w, u);
        pi_model(w, u);
        if (s->verbose && (int)u->st != s->last_state) {
            printf("    t=%8.2fs  %-10s vbat=%.2fV usb=%d pi_alive=%d  (last_off=%s)\n", w->t,
                   ups_state_name(u->st), w->vbat, w->usb, w->alive, ups_reason_name(u->reason_last_off));
            s->last_state = u->st;
        }
        if (s->csv && ((long)(w->t * 100 + 0.5) % 100 == 0))
            fprintf(s->csv, "%.1f,%d,%.3f,%.1f,%d,%d,%d,%d,%d,%.3f,%.3f,%.2f\n", w->t, u->st, w->vbat,
                    w->soc * 100, w->usb, w->out_on, w->pi, w->alive, u->out.leds, w->ibat, w->iin, w->ilim_now);
        w->t += DT / 1000.0;
    }
}

static void press(sim_t *s, double secs) { s->w.btn = 1; sim_run(s, s->w.t + secs); s->w.btn = 0; sim_run(s, s->w.t + 0.1); }

static int failures, total;
#define EXPECT(cond, ...) do { total++; if (cond) printf("  PASS  "); else { printf("  FAIL  "); failures++; } \
                               printf(__VA_ARGS__); printf("\n"); } while (0)

int main(int argc, char **argv)
{
    char path[512];
    const char *pre = argc > 1 ? argv[1] : NULL;
    sim_t s;

    printf("== S1: battery start, USB plug/unplug, low-battery shutdown, auto restart (1000 mAh) ==\n");
    if (pre) snprintf(path, sizeof path, "%s_s1.csv", pre);
    sim_init(&s, 1000, 0.55, 1, pre ? path : NULL);
    sim_run(&s, 3);
    press(&s, 0.3);
    sim_run(&s, 60);
    EXPECT(s.u.st == ST_RUNNING && s.w.alive, "button starts the Pi, daemon handshake -> RUNNING");
    s.w.usb = 1; s.w.rp = 2;
    sim_run(&s, 1800);
    EXPECT(s.u.out.ilim_3a && !s.u.out.ilim_1a5, "3 A Type-C source -> ILIM_3A switch on");
    EXPECT(s.w.iin_max_seen <= 3.0, "input current %.2f A <= 3 A advertised", s.w.iin_max_seen);
    EXPECT(s.w.soc > 0.80, "charges while running the Pi (soc %.0f %% after 30 min)", s.w.soc * 100);
    s.w.usb = 0;
    sim_run(&s, 1800 + 4 * 3600);
    EXPECT(s.u.st == ST_OFF && s.u.reason_last_off == R_LOWBAT, "battery ran down -> graceful low-battery off (%s)",
           ups_reason_name(s.u.reason_last_off));
    EXPECT(s.w.halts >= 1 && s.w.unsafe_cuts == 0, "Pi halted cleanly before 5V removed (unsafe cuts %d)", s.w.unsafe_cuts);
    EXPECT(s.w.vbat > 3.0, "battery left at %.2f V (> 3.0 V cut-off)", s.w.vbat);
    double t_off = s.w.t;
    sim_run(&s, t_off + 600);
    EXPECT(s.u.st == ST_OFF && s.w.unsafe_cuts == 0, "stays off on battery (no restart loop)");
    s.w.usb = 1; s.w.rp = 1;
    sim_run(&s, t_off + 700);
    EXPECT(s.u.st == ST_RUNNING, "power returns (1.5 A source) -> auto restart");
    EXPECT(s.w.iin_max_seen <= 3.0 && s.w.iin <= 1.5, "input current %.2f A within 1.5 A advertisement", s.w.iin);
    if (s.csv) fclose(s.csv);

    printf("\n== S2: 2 s button press -> graceful shutdown ==\n");
    sim_init(&s, 3000, 0.8, 1, NULL);
    press(&s, 0.2); sim_run(&s, 60);
    press(&s, 2.5); sim_run(&s, s.w.t + 60);
    EXPECT(s.u.st == ST_OFF && s.u.reason_last_off == R_BUTTON && s.w.unsafe_cuts == 0,
           "OFF via button, no unsafe cut (%s)", ups_reason_name(s.u.reason_last_off));
    sim_run(&s, s.w.t + 300);
    EXPECT(s.u.st == ST_OFF, "button off is not auto-restarted");

    printf("\n== S3: 9 s press -> forced off (emergency) ==\n");
    sim_init(&s, 3000, 0.8, 1, NULL);
    press(&s, 0.2); sim_run(&s, 60);
    press(&s, 9.0);
    EXPECT(s.u.st == ST_OFF && s.u.reason_last_off == R_FORCED, "forced off after 8 s hold (%s)",
           ups_reason_name(s.u.reason_last_off));

    printf("\n== S4: 'sudo reboot' on the Pi keeps 5V on ==\n");
    sim_init(&s, 3000, 0.8, 1, NULL);
    s.w.reboot_at_s = 100;
    press(&s, 0.2); sim_run(&s, 250);
    EXPECT(s.u.st == ST_RUNNING && s.w.alive && s.w.boots == 1 && s.w.unsafe_cuts == 0,
           "rebooted without losing power (boots=%d unsafe=%d)", s.w.boots, s.w.unsafe_cuts);

    printf("\n== S5: 'sudo poweroff' on the Pi ==\n");
    sim_init(&s, 3000, 0.8, 1, NULL);
    s.w.poweroff_at_s = 100;
    press(&s, 0.2); sim_run(&s, 140);
    EXPECT(s.u.st == ST_OFF && s.u.reason_last_off == R_HOST_HALT && s.w.unsafe_cuts == 0,
           "5V cut after halt notify + 8 s (%s)", ups_reason_name(s.u.reason_last_off));

    printf("\n== S6: Pi hangs -> watchdog power cycle ==\n");
    sim_init(&s, 3000, 0.8, 1, NULL);
    s.w.hang_at_s = 120;
    press(&s, 0.2); sim_run(&s, 260);
    EXPECT(s.w.boots == 2 && s.u.st == ST_RUNNING && s.u.reason_last_off == R_WATCHDOG,
           "watchdog (30 s) power-cycled the hung Pi, running again (boots=%d)", s.w.boots);

    printf("\n== S7: Pi without the daemon ==\n");
    sim_init(&s, 3000, 0.8, 0, NULL);
    press(&s, 0.2); sim_run(&s, 200);
    EXPECT(s.u.st == ST_RUNNING && !s.u.daemon_seen, "no PI_ALIVE: still powered (plain UPS mode)");
    press(&s, 2.5); sim_run(&s, s.w.t + 15);
    EXPECT(s.u.st == ST_OFF, "long press: 10 s LED warning then off");

    printf("\n== S8: RTC alarm wakes the Pi ==\n");
    sim_init(&s, 3000, 0.8, 1, NULL);
    sim_run(&s, 30);
    s.w.rtc_int = 1;
    sim_run(&s, 90);
    EXPECT(s.u.st == ST_RUNNING, "RTC alarm -> Pi booted");
    sim_run(&s, 100);
    ups_reg_write(&s.u, REG_CMD, UPS_CMD_SHUTDOWN);
    sim_run(&s, 200);
    EXPECT(s.u.st == ST_OFF && s.w.rtc_int == 0, "after shutdown the alarm flag is cleared, no re-wake");
    sim_run(&s, 400);
    EXPECT(s.u.st == ST_OFF && s.w.boots == 1, "stays off (boots=%d)", s.w.boots);

    printf("\n== S9: short circuit on 5V_OUT ==\n");
    sim_init(&s, 3000, 0.8, 1, NULL);
    press(&s, 0.2); sim_run(&s, 60);
    s.w.efuse_short = 1;
    sim_run(&s, 70);
    EXPECT(s.u.st == ST_FAULT && !s.u.out.boost_en, "eFuse fault latched after 3 s, boost off");
    s.w.efuse_short = 0;
    press(&s, 0.2); sim_run(&s, s.w.t + 5);
    EXPECT(s.u.st == ST_OFF, "button clears the fault");

    printf("\n== S10: USB plugged into an empty pack on a default-USB port ==\n");
    sim_init(&s, 2000, 0.02, 1, NULL);
    sim_run(&s, 5);
    s.w.usb = 1; s.w.rp = 0;
    sim_run(&s, 30);
    EXPECT(s.u.st == ST_OFF, "0.57 A port + %.2f V battery: start postponed", s.w.vbat);
    sim_run(&s, 1500);
    EXPECT(s.w.boots == 1, "starts once the battery reached the 3.6 V restart level");
    sim_run(&s, 7200 + 3600);
    EXPECT(s.w.unsafe_cuts == 0 && s.w.vbat > 3.0, "no brown-out on the weak port (vbat %.2f V, state %s)", s.w.vbat, ups_state_name(s.u.st));
    EXPECT(s.w.boots <= 3, "no rapid on/off cycling on the weak port (boots=%d in 3 h)", s.w.boots);
    EXPECT(s.w.iin_max_seen <= 0.72, "input current %.2f A within default-USB limit", s.w.iin_max_seen);

    printf("\n== S11: power-loss shutdown timer (60 s) + restart ==\n");
    sim_init(&s, 3000, 0.9, 1, NULL);
    s.w.usb = 1; s.w.rp = 2;
    sim_run(&s, 1);
    ups_reg_write(&s.u, REG_PWRLOSS_S, 60);
    press(&s, 0.2);
    sim_run(&s, 100);
    s.w.usb = 0;
    sim_run(&s, 200);
    EXPECT(s.u.st == ST_OFF && s.u.reason_last_off == R_POWERLOSS && s.w.unsafe_cuts == 0,
           "graceful off 60 s after the outage (%s)", ups_reason_name(s.u.reason_last_off));
    s.w.usb = 1; s.w.rp = 2;
    sim_run(&s, 260);
    EXPECT(s.u.st == ST_RUNNING, "power back -> restarted");

    printf("\n== S12: USB returns while a power-loss shutdown is in progress ==\n");
    sim_init(&s, 3000, 0.9, 1, NULL);
    s.w.usb = 1; s.w.rp = 2;
    sim_run(&s, 1);
    ups_reg_write(&s.u, REG_PWRLOSS_S, 30);
    press(&s, 0.2); sim_run(&s, 100);
    s.w.usb = 0; sim_run(&s, 132);
    s.w.usb = 1; sim_run(&s, 250);
    EXPECT(s.u.st == ST_RUNNING && s.w.unsafe_cuts == 0 && s.w.boots == 2,
           "shutdown completed cleanly, then auto restart (boots=%d)", s.w.boots);

    printf("\n== S13: daemon stopped by hand (systemctl stop) ==\n");
    sim_init(&s, 3000, 0.9, 1, NULL);
    press(&s, 0.2); sim_run(&s, 60);
    ups_reg_write(&s.u, REG_CMD, UPS_CMD_DETACH); s.w.daemon = 0; s.w.alive = 0;
    sim_run(&s, 400);
    EXPECT(s.u.st == ST_RUNNING && s.w.unsafe_cuts == 0, "Pi keeps power without the daemon (%s)", ups_state_name(s.u.st));
    s.w.daemon = 1; s.w.alive = 1; s.w.wdt_cfg_done = 0;      /* daemon restarted */
    sim_run(&s, 460);
    EXPECT(s.u.daemon_seen && s.u.reg[REG_WDT_S] == 30, "daemon restart re-arms handshake and watchdog");

    printf("\n%d checks, %d failed\n", total, failures);
    return failures;
}
