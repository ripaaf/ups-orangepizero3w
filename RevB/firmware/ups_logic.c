/*
 * OPI3W UPS Rev B - supervisor state machine.  See ups_logic.h.
 *
 *  OFF --(button / USB attach / power returns / RTC alarm)--> BOOTING
 *  BOOTING --(PI_ALIVE high)--> RUNNING (daemon_seen = 1)
 *  BOOTING --(120 s, no PI_ALIVE)--> RUNNING (no daemon: hard-cut policy)
 *  RUNNING --(2 s press / low battery / power loss timer / I2C cmd / wdt)--> SHDN_REQ
 *  RUNNING --(halt notify from systemd-shutdown hook, or PI_ALIVE low 120 s)--> HALT_WAIT
 *  SHDN_REQ --(halt notify / PI_ALIVE low (+30 s) / 90 s timeout)--> HALT_WAIT
 *  HALT_WAIT --(off delay, default 8 s)--> OFF or CYCLE_WAIT (power cycle)
 *  any on-state --(8 s press / VBAT < 3.0 V / eFuse latched fault)--> OFF / FAULT
 */
#include "ups_logic.h"
#include <string.h>

static const uint16_t ocv_mv[11] = {3300, 3550, 3650, 3700, 3740, 3780,
                                    3830, 3900, 3980, 4070, 4170};

uint8_t ups_soc_from_mv(uint16_t mv)
{
    if (mv <= ocv_mv[0]) return 0;
    if (mv >= ocv_mv[10]) return 100;
    for (uint8_t i = 1; i < 11; i++)
        if (mv < ocv_mv[i])
            return (uint8_t)((i - 1) * 10 + (uint32_t)(mv - ocv_mv[i - 1]) * 10 /
                                                (ocv_mv[i] - ocv_mv[i - 1]));
    return 100;
}

const char *ups_state_name(ups_state_t s)
{
    static const char *n[] = {"OFF", "BOOTING", "RUNNING", "SHDN_REQ", "HALT_WAIT",
                              "CYCLE_WAIT", "FAULT"};
    return s <= ST_FAULT ? n[s] : "?";
}

const char *ups_reason_name(uint8_t r)
{
    static const char *n[] = {"none", "button", "low-battery", "critical-battery",
                              "power-loss", "host-command", "host-halt", "watchdog",
                              "forced", "efuse"};
    return r <= R_EFUSE ? n[r] : "?";
}

void ups_init(ups_t *u)
{
    memset(u, 0, sizeof(*u));
    u->reg[REG_CFG] = UPS_CFG_AUTO_ON_USB | UPS_CFG_AUTO_RESTART | UPS_CFG_BTN_SHUTDOWN |
                      UPS_CFG_RTC_WAKE;
    u->reg[REG_LOWBAT] = 3300 / 20;
    u->reg[REG_RESTART_MV] = 3600 / 20;
    u->reg[REG_OFF_DELAY_S] = 8;
    u->st = ST_OFF;
    u->vbus_prev = 1;    /* do not treat "already plugged at reset" as an attach event */
    u->off_since_ms = 0;
}

static void go(ups_t *u, ups_state_t s)
{
    u->st = s;
    u->st_ms = 0;
}

static void power_off(ups_t *u, uint8_t reason)
{
    u->reason_last_off = reason;
    u->restart_armed = (reason == R_LOWBAT || reason == R_CRITBAT || reason == R_POWERLOSS);
    u->weak_lowbat = (reason == R_LOWBAT || reason == R_CRITBAT) && u->vbus_prev;
    u->off_since_ms = u->t_ms;
    u->daemon_seen = 0;
    u->pending_on = 0;
    go(u, ST_OFF);
}

static void request_shutdown(ups_t *u, uint8_t reason)
{
    u->reason_shdn = reason;
    go(u, ST_SHDN_REQ);
}

/* extra_ms: 0 = Pi confirmed halt (notify) -> standard off delay;
 *           1 = cut immediately; otherwise off delay + extra margin */
static void halt_wait(ups_t *u, uint8_t reason, uint32_t extra_ms)
{
    u->reason_shdn = reason;
    u->halt_delay_ms = extra_ms == 1 ? 0 : (uint32_t)u->reg[REG_OFF_DELAY_S] * 1000 + extra_ms;
    go(u, ST_HALT_WAIT);
}

static void power_on(ups_t *u)
{
    u->wdt_ms = 0;
    u->alive_ms = 0;
    u->reason_shdn = R_NONE;
    u->restart_armed = 0;
    u->pending_on = 0;
    go(u, ST_BOOTING);
}

uint8_t ups_reg_read(ups_t *u, uint8_t reg)
{
    if (reg >= REG_COUNT) return 0xFF;
    return u->reg[reg];
}

void ups_reg_write(ups_t *u, uint8_t reg, uint8_t val)
{
    switch (reg) {
    case REG_CMD:       u->cmd = val; break;
    case REG_WDT_KICK:  u->wdt_ms = 0; break;
    case REG_CFG: case REG_PWRLOSS_S: case REG_WDT_S: case REG_OFF_DELAY_S:
        u->reg[reg] = val; u->wdt_ms = 0; break;
    case REG_LOWBAT:     if (val >= 3000 / 20 && val <= 3700 / 20) u->reg[reg] = val; break;
    case REG_RESTART_MV: if (val >= 3300 / 20 && val <= 4100 / 20) u->reg[reg] = val; break;
    default: break;      /* read-only */
    }
}

void ups_step(ups_t *u, const ups_in_t *in, uint16_t dt_ms)
{
    ups_out_t *o = &u->out;
    const uint8_t usb = in->vbus_mv > VBUS_PRESENT_MV;
    const uint8_t cfg = u->reg[REG_CFG];
    const uint8_t on = (u->st != ST_OFF && u->st != ST_CYCLE_WAIT && u->st != ST_FAULT);
    const uint16_t lowbat_mv = (uint16_t)u->reg[REG_LOWBAT] * 20;
    uint8_t press_short = 0, press_long = 0, press_force = 0;

    u->t_ms += dt_ms;
    u->st_ms += dt_ms;

    /* ---- input current limit from the Type-C advertisement ------------- */
    u->ilim_code = !usb ? 3 : in->rp_3a ? 2 : in->rp_1a5 ? 1 : 0;
    o->ilim_3a = (u->ilim_code == 2);
    o->ilim_1a5 = (u->ilim_code == 1);
    o->rp_pullups = usb;

    /* ---- button: short (<2 s), long (2 s, fires while held), force (8 s) - */
    if (in->btn) {
        u->btn_ms += dt_ms;
        if (!u->btn_handled && u->btn_ms >= T_BTN_LONG && on) { press_long = 1; u->btn_handled = 1; }
        if (u->btn_ms >= T_BTN_FORCE && u->btn_handled != 2 && on) { press_force = 1; u->btn_handled = 2; }
    } else {
        if (u->btn_prev && u->btn_ms >= T_BTN_SHORT && !u->btn_handled) press_short = 1;
        u->btn_ms = 0;
        u->btn_handled = 0;
    }
    u->btn_prev = in->btn;
    if (press_short) u->show_ms = 5000;            /* show gauge 5 s */

    /* ---- battery supervision ------------------------------------------- */
    /* a 0.5 A port cannot carry the Pi: the battery still discharges there */
    const uint8_t drains = !usb || u->ilim_code == 0;
    u->low_ms = (drains && in->vbat_mv < lowbat_mv) ? u->low_ms + dt_ms : 0;
    u->crit_ms = (drains && in->vbat_mv < VBAT_CRIT_MV) ? u->crit_ms + dt_ms : 0;
    u->nobus_ms = usb ? 0 : u->nobus_ms + dt_ms;
    u->flt_ms = (in->efuse_flt && o->boost_en) ? u->flt_ms + dt_ms : 0;
    if (in->soc_gauge <= 100) u->soc = in->soc_gauge;
    else {
        /* voltage estimate, IR-compensated for the boost load on battery (~0.1 ohm path) */
        uint32_t mv = in->vbat_mv;
        if (!usb && in->vbat_mv > 2500) mv += (uint32_t)in->iout_ma * 5120u / in->vbat_mv * 100u / 900u;
        u->soc = ups_soc_from_mv(mv > 0xFFFF ? 0xFFFF : (uint16_t)mv);
    }

    /* ---- global overrides ---------------------------------------------- */
    if (on && press_force) power_off(u, R_FORCED);
    else if (on && u->crit_ms >= T_CRIT_DEB) power_off(u, R_CRITBAT);
    else if (on && u->flt_ms >= T_FLT_LATCH) { power_off(u, R_EFUSE); go(u, ST_FAULT); }

    /* ---- state machine -------------------------------------------------- */
    switch (u->st) {
    case ST_OFF: {
        /* >= 1.5 A source runs the Pi without the battery; a 0.5 A port or the
         * battery alone needs enough charge to finish booting and shut down */
        uint8_t can_start = usb ? (u->ilim_code >= 1 ||
                                   in->vbat_mv >= (uint16_t)u->reg[REG_RESTART_MV] * 20)
                                : (in->vbat_mv >= VBAT_START_MV);
        uint8_t want = 0;
        if (press_short) want = 1;
        if (usb && !u->vbus_prev && (cfg & UPS_CFG_AUTO_ON_USB)) want = 1;
        /* restart after a power-loss/low-battery off once power is back; on a
         * weak (0.5 A) port that already failed to carry the Pi, wait for a
         * nearly full battery so the Pi does not cycle every few minutes   */
        if (u->restart_armed && usb && (cfg & UPS_CFG_AUTO_RESTART) &&
            (u->ilim_code >= 1 ||
             in->vbat_mv >= (u->weak_lowbat ? 4100 : (uint16_t)u->reg[REG_RESTART_MV] * 20)))
            want = 1;
        if (in->rtc_int && !u->rtc_prev && (cfg & UPS_CFG_RTC_WAKE)) want = 1;   /* alarm edge */
        if (want) u->pending_on = 1;
        if (!usb && u->vbus_prev) u->pending_on = 0;      /* request dies with the source */
        if (u->ilim_code >= 1 || press_short) u->weak_lowbat = 0;
        if (u->pending_on && can_start && u->t_ms - u->off_since_ms >= 2000) power_on(u);
        break;
    }
    case ST_BOOTING:
        if (in->pi_alive) { u->daemon_seen = 1; go(u, ST_RUNNING); }
        else if (u->st_ms >= T_BOOT_TIMEOUT) go(u, ST_RUNNING);   /* no daemon installed */
        else if (press_long && (cfg & UPS_CFG_BTN_SHUTDOWN)) power_off(u, R_BUTTON);
        break;
    case ST_RUNNING:
        if (in->pi_alive) u->daemon_seen = 1;
        u->wdt_ms = in->pi_alive ? u->wdt_ms + dt_ms : 0;   /* paused while the OS (re)boots */
        /* PI_ALIVE low: either a reboot (comes back) or a halt without notify */
        u->alive_ms = (u->daemon_seen && !in->pi_alive) ? u->alive_ms + dt_ms : 0;
        if (u->cmd == UPS_CMD_DETACH) {          /* nobody to hand-shake with any more */
            u->daemon_seen = 0; u->alive_ms = 0; u->reg[REG_WDT_S] = 0;
        }
        else if (u->cmd == UPS_CMD_HALT_NOTIFY) halt_wait(u, R_HOST_HALT, 0);
        else if (u->alive_ms >= T_ALIVE_LOST) halt_wait(u, R_HOST_HALT, 0);
        else if (press_long && (cfg & UPS_CFG_BTN_SHUTDOWN)) request_shutdown(u, R_BUTTON);
        else if (u->low_ms >= T_LOWBAT_DEB) request_shutdown(u, R_LOWBAT);
        else if (u->reg[REG_PWRLOSS_S] && u->nobus_ms >= (uint32_t)u->reg[REG_PWRLOSS_S] * 1000)
            request_shutdown(u, R_POWERLOSS);
        else if (u->cmd == UPS_CMD_SHUTDOWN) request_shutdown(u, R_HOST_CMD);
        else if (u->cmd == UPS_CMD_POWERCYCLE) { u->pending_cycle = 1; request_shutdown(u, R_HOST_CMD); }
        else if (u->reg[REG_WDT_S] && u->daemon_seen && in->pi_alive &&
                 u->wdt_ms >= (uint32_t)u->reg[REG_WDT_S] * 1000) {
            u->reason_last_off = R_WATCHDOG;            /* Pi is hung: no handshake possible */
            u->pending_cycle = 1;
            go(u, ST_CYCLE_WAIT);
        }
        u->cmd = 0;
        break;
    case ST_SHDN_REQ:
        if (u->cmd == UPS_CMD_HALT_NOTIFY) halt_wait(u, u->reason_shdn, 0);
        else if (!u->daemon_seen) {                  /* nobody listens: warn 10 s, then cut */
            if (u->st_ms >= T_NODAEMON_CUT) halt_wait(u, u->reason_shdn, 1);
        } else if (!in->pi_alive) halt_wait(u, u->reason_shdn, T_HALT_MARGIN);
        else if (u->st_ms >= T_SHDN_TIMEOUT) halt_wait(u, u->reason_shdn, 1);
        u->cmd = 0;
        break;
    case ST_HALT_WAIT:
        if (u->cmd == UPS_CMD_HALT_NOTIFY && u->halt_delay_ms > u->st_ms + (uint32_t)u->reg[REG_OFF_DELAY_S] * 1000)
            u->halt_delay_ms = u->st_ms + (uint32_t)u->reg[REG_OFF_DELAY_S] * 1000;  /* confirmed halt */
        u->cmd = 0;
        if (u->st_ms >= u->halt_delay_ms) {
            uint8_t r = u->reason_shdn ? u->reason_shdn : R_HOST_HALT;
            if (u->pending_cycle) { u->reason_last_off = r; go(u, ST_CYCLE_WAIT); }
            else power_off(u, r);
        }
        break;
    case ST_CYCLE_WAIT:
        if (u->st_ms >= T_CYCLE_OFF) { u->pending_cycle = 0; power_on(u); }
        break;
    case ST_FAULT:
        if (press_short || u->cmd == UPS_CMD_CLEAR_FAULT) { u->cmd = 0; go(u, ST_OFF); u->off_since_ms = 0; }
        break;
    }
    u->vbus_prev = usb;
    u->rtc_prev = in->rtc_int;

    /* ---- outputs -------------------------------------------------------- */
    o->boost_en = (u->st == ST_BOOTING || u->st == ST_RUNNING || u->st == ST_SHDN_REQ ||
                   u->st == ST_HALT_WAIT);
    o->shdn_req = (u->st == ST_SHDN_REQ && in->pi_alive);
    o->host_int = (u->st == ST_SHDN_REQ) || (o->boost_en && in->alert);
    if (o->boost_en) u->off_since_ms = u->t_ms;
    o->i2c_host = !o->boost_en && (u->t_ms - u->off_since_ms >= T_I2C_HOST_DLY);

    /* LEDs: battery gauge (1..4 bars), charging = next bar breathes at 1 Hz,
     * shutdown pending = all blink 4 Hz, fault = LED1 blinks 8 Hz.
     * Off while the UPS is off on battery (unless the button was pressed).    */
    {
        uint8_t bars = u->soc >= 88 ? 4 : u->soc >= 63 ? 3 : u->soc >= 38 ? 2 : u->soc >= 13 ? 1 : 0;
        uint8_t blink1 = (u->t_ms / 500) & 1, blink4 = (u->t_ms / 125) & 1, blink8 = (u->t_ms / 62) & 1;
        uint8_t charging = usb && u->soc < 100;
        uint8_t leds = (uint8_t)((1u << bars) - 1);
        if (charging && bars < 4 && blink1) leds |= (uint8_t)(1u << bars);
        if (bars == 0 && !usb) leds = blink1;         /* empty: LED1 blinks */
        u->show_ms = u->show_ms > dt_ms ? u->show_ms - dt_ms : 0;
        if (u->st == ST_SHDN_REQ || u->st == ST_HALT_WAIT) leds = blink4 ? 0x0F : 0;
        else if (u->st == ST_FAULT) leds = blink8;
        else if (!o->boost_en && !usb && !u->show_ms) leds = 0;
        o->leds = leds;
    }
    o->fast_tick = (o->boost_en || usb || in->btn || u->show_ms);

    /* ---- register mirror ------------------------------------------------ */
    u->reg[REG_ID] = UPS_I2C_ADDR;
    u->reg[REG_VERSION] = UPS_FW_VERSION;
    u->reg[REG_STATE] = (uint8_t)u->st;
    u->reg[REG_FLAGS] = (usb ? UPS_F_USB : 0) | ((usb && u->soc < 100) ? UPS_F_CHARGING : 0) |
                        (u->low_ms ? UPS_F_LOWBAT : 0) | (in->efuse_flt ? UPS_F_EFUSE_FLT : 0) |
                        (in->pi_alive ? UPS_F_PI_ALIVE : 0) | (o->shdn_req ? UPS_F_SHDN_REQ : 0) |
                        (in->alert ? UPS_F_ALERT : 0) | (o->boost_en ? UPS_F_OUT_ON : 0);
    u->reg[REG_VBAT_L] = (uint8_t)in->vbat_mv; u->reg[REG_VBAT_H] = (uint8_t)(in->vbat_mv >> 8);
    u->reg[REG_VBUS_L] = (uint8_t)in->vbus_mv; u->reg[REG_VBUS_H] = (uint8_t)(in->vbus_mv >> 8);
    u->reg[REG_IOUT_L] = (uint8_t)in->iout_ma; u->reg[REG_IOUT_H] = (uint8_t)(in->iout_ma >> 8);
    u->reg[REG_SOC] = u->soc;
    u->reg[REG_ILIM] = u->ilim_code;
    u->reg[REG_LAST_OFF] = u->reason_last_off;
    u->reg[REG_SHDN_REASON] = u->reason_shdn;
}
