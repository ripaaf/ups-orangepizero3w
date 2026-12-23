/*
 * OPI3W UPS Rev B - supervisor logic (hardware independent).
 * The same file is compiled for the ATtiny1617 (main_avr.c) and for the PC
 * system simulator (../sim/fw_sim.c), so what is simulated is what ships.
 */
#ifndef UPS_LOGIC_H
#define UPS_LOGIC_H
#include <stdint.h>

#define UPS_FW_VERSION 0x10           /* 1.0 */
#define UPS_I2C_ADDR   0x57

/* ---- I2C client register map (Pi side, address 0x57) -------------------- */
enum {
    REG_ID          = 0x00, /* R  : 0x57                                    */
    REG_VERSION     = 0x01, /* R  : firmware version                        */
    REG_STATE       = 0x02, /* R  : ups_state_t                             */
    REG_FLAGS       = 0x03, /* R  : UPS_F_* bits                            */
    REG_VBAT_L      = 0x04, /* R  : battery mV (16 bit LE)                  */
    REG_VBAT_H      = 0x05,
    REG_VBUS_L      = 0x06, /* R  : USB input mV                            */
    REG_VBUS_H      = 0x07,
    REG_IOUT_L      = 0x08, /* R  : 5V output mA                            */
    REG_IOUT_H      = 0x09,
    REG_SOC         = 0x0A, /* R  : state of charge % (voltage based)       */
    REG_ILIM        = 0x0B, /* R  : input limit 0=0.5A 1=1.5A 2=3A 3=none   */
    REG_LAST_OFF    = 0x0C, /* R  : reason of last power-off (ups_reason_t) */
    REG_SHDN_REASON = 0x0D, /* R  : reason of pending shutdown request      */
    REG_CMD         = 0x10, /* W  : UPS_CMD_*                               */
    REG_CFG         = 0x11, /* RW : UPS_CFG_* bits (default 0x07)           */
    REG_LOWBAT      = 0x12, /* RW : low-battery shutdown, mV/20 (165=3.30V) */
    REG_PWRLOSS_S   = 0x13, /* RW : shutdown after N s on battery (0 = off) */
    REG_WDT_S       = 0x14, /* RW : host watchdog timeout s (0 = off)       */
    REG_WDT_KICK    = 0x15, /* W  : any write kicks the watchdog            */
    REG_OFF_DELAY_S = 0x16, /* RW : cut 5V this many s after Pi halted      */
    REG_RESTART_MV  = 0x17, /* RW : auto-restart battery level, mV/20       */
    REG_COUNT
};

enum { UPS_CMD_NONE = 0,
       UPS_CMD_SHUTDOWN    = 0xA5,  /* ask the Pi to shut down, then cut 5V        */
       UPS_CMD_POWERCYCLE  = 0xC3,  /* same, then power on again after 5 s         */
       UPS_CMD_HALT_NOTIFY = 0xB2,  /* sent by the systemd-shutdown hook on poweroff */
       UPS_CMD_DETACH      = 0x3C,  /* daemon stopped by hand: plain UPS mode, no wdt */
       UPS_CMD_CLEAR_FAULT = 0x5A };

#define UPS_CFG_AUTO_ON_USB    0x01 /* power on when USB power is attached     */
#define UPS_CFG_AUTO_RESTART   0x02 /* power on again after a power-loss off   */
#define UPS_CFG_BTN_SHUTDOWN   0x04 /* 2 s press requests graceful shutdown     */
#define UPS_CFG_RTC_WAKE       0x08 /* RTC alarm (INT low) powers the Pi on     */

#define UPS_F_USB        0x01
#define UPS_F_CHARGING   0x02
#define UPS_F_LOWBAT     0x04
#define UPS_F_EFUSE_FLT  0x08
#define UPS_F_PI_ALIVE   0x10
#define UPS_F_SHDN_REQ   0x20
#define UPS_F_ALERT      0x40   /* charger / gauge interrupt line asserted  */
#define UPS_F_OUT_ON     0x80

typedef enum { ST_OFF = 0, ST_BOOTING, ST_RUNNING, ST_SHDN_REQ, ST_HALT_WAIT,
               ST_CYCLE_WAIT, ST_FAULT } ups_state_t;

typedef enum { R_NONE = 0, R_BUTTON, R_LOWBAT, R_CRITBAT, R_POWERLOSS,
               R_HOST_CMD, R_HOST_HALT, R_WATCHDOG, R_FORCED, R_EFUSE } ups_reason_t;

/* ---- what the hardware layer reports every tick ------------------------- */
typedef struct {
    uint16_t vbat_mv, vbus_mv, iout_ma;
    uint8_t  btn;        /* 1 = pressed (BTN_N high)                         */
    uint8_t  pi_alive;   /* MCU_PI_ALIVE                                     */
    uint8_t  efuse_flt;  /* 1 = EFUSE_FLT_N low                              */
    uint8_t  alert;      /* 1 = SYS_ALERT_N low                              */
    uint8_t  rtc_int;    /* 1 = RTC_INT_N low                                */
    uint8_t  rp_3a;      /* 1 = RP_3A_N low  (valid when USB present)        */
    uint8_t  rp_1a5;     /* 1 = RP_1A5_N low                                 */
    uint8_t  soc_gauge;  /* MAX17048 SOC % read while MCU owns the bus, 0xFF = unknown */
} ups_in_t;

/* ---- what the logic wants the hardware to do ---------------------------- */
typedef struct {
    uint8_t boost_en;    /* BOOST_EN: TPS61088 + eFuse -> Pi 5V               */
    uint8_t ilim_1a5, ilim_3a;
    uint8_t shdn_req;    /* MCU_SHDN_REQ (only ever high while Pi is alive)   */
    uint8_t host_int;    /* 1 = pull PI_UPS_INT_N low                         */
    uint8_t leds;        /* bit0..3 = LED_B1..4                               */
    uint8_t rp_pullups;  /* enable pull-ups on RP_xx_N (only with USB)        */
    uint8_t i2c_host;    /* 1 = MCU may master the local I2C bus (Pi is off)  */
    uint8_t fast_tick;   /* 0 = logic is idle, hardware may slow down ADC     */
} ups_out_t;

typedef struct {
    ups_state_t st;
    uint32_t t_ms, st_ms;          /* uptime, time in current state         */
    uint32_t btn_ms, nobus_ms, low_ms, crit_ms, flt_ms, wdt_ms, alive_ms;
    uint32_t off_since_ms;
    uint8_t  btn_prev, btn_handled, vbus_prev, rtc_prev, daemon_seen, pending_cycle;
    uint8_t  reg[REG_COUNT];
    uint8_t  reason_last_off, reason_shdn, ilim_code;
    uint8_t  soc, cmd;
    uint8_t  restart_armed;        /* power-loss off: restart when power OK  */
    uint8_t  pending_on;           /* start requested but battery too low    */
    uint8_t  weak_lowbat;          /* low-battery off happened on a weak port */
    uint16_t show_ms;              /* battery gauge on LEDs after a press    */
    uint32_t halt_delay_ms;        /* HALT_WAIT duration                     */
    ups_out_t out;
} ups_t;

void    ups_init(ups_t *u);
void    ups_step(ups_t *u, const ups_in_t *in, uint16_t dt_ms);
uint8_t ups_reg_read(ups_t *u, uint8_t reg);
void    ups_reg_write(ups_t *u, uint8_t reg, uint8_t val);
uint8_t ups_soc_from_mv(uint16_t mv);
const char *ups_state_name(ups_state_t s);
const char *ups_reason_name(uint8_t r);

/* timing constants (ms) - exported so the simulator can assert them */
#define T_BTN_SHORT      50
#define T_BTN_LONG     2000      /* graceful shutdown request              */
#define T_BTN_FORCE    8000      /* hard off (BQ25895 /QON reset is 12 s)  */
#define T_BOOT_TIMEOUT 120000UL  /* no PI_ALIVE: assume no daemon          */
#define T_SHDN_TIMEOUT  90000UL  /* Pi must halt within this after request */
#define T_ALIVE_LOST   120000UL  /* PI_ALIVE low this long = halted (reboot ok) */
#define T_HALT_MARGIN   30000UL  /* daemon gone but no halt notify: margin   */
#define T_NODAEMON_CUT  10000UL  /* no daemon: warn, then cut              */
#define T_LOWBAT_DEB     5000
#define T_CRIT_DEB       1000
#define T_CYCLE_OFF      5000
#define T_FLT_LATCH      3000
#define T_I2C_HOST_DLY   3000    /* Pi 3V3 is gone before MCU masters bus   */
#define VBUS_PRESENT_MV  4200
#define VBAT_CRIT_MV     3000
#define VBAT_START_MV    3300    /* minimum to start on battery alone      */
#endif
