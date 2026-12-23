/*
 * OPI3W UPS Rev B - ATtiny1617 hardware layer.
 *
 *  Pin map (schematic sheet "mcu"):
 *   PA0 UPDI          PA1 VBAT_SNS (BAT/2)  PA2 VBUS_SNS (x0.2126)  PA3 IOUT_SNS (0.1654 V/A)
 *   PA4..PA7 LED_B1..LED_B4 (active high)
 *   PB0 SCL_L  PB1 SDA_L (TWI0)   PB2 BOOST_EN   PB3 BTN_N (HIGH = pressed)
 *   PB4 ILIM_1A5  PB5 ILIM_3A     PB6 RP_1A5_N   PB7 RP_3A_N (STUSB4500L open drain)
 *   PC0 MCU_SHDN_REQ  PC1 MCU_PI_ALIVE  PC2 RTC_INT_N  PC3 EFUSE_FLT_N
 *   PC4 MCU_HOST_INT (open drain to PI_UPS_INT_N)       PC5 SYS_ALERT_N
 *
 *  Clock: 20 MHz oscillator / 6 = 3.33 MHz (fuse default, safe down to 1.8 V).
 *  Tick : RTC PIT 64 Hz from the internal 32 kHz oscillator; STANDBY sleep between ticks.
 *  I2C  : client 0x57 while the Pi is powered (the Pi is the only host then);
 *         host on the local bus only when 5V_OUT has been off for 3 s, to
 *         configure the BQ25895, read the MAX17048 and clear the RTC alarm.
 *
 *  Build: make  (avr-gcc -mmcu=attiny1617), flash via UPDI (pymcuprog / SerialUPDI).
 */
#ifndef F_CPU
#define F_CPU 3333333UL
#endif
#include <avr/io.h>
#include <avr/interrupt.h>
#include <avr/sleep.h>
#include <avr/wdt.h>
#include <avr/cpufunc.h>
#include <util/atomic.h>
#include "ups_logic.h"

#define ADDR_BQ25895  0x6A
#define ADDR_MAX17048 0x36
#define ADDR_PCF85063 0x51

static ups_t ups;
static volatile uint8_t tick;
static uint8_t gauge_soc = 0xFF;

/* ---------------- I2C client: writes are queued, applied in the main loop - */
#define WQ 8
static volatile uint8_t wq_reg[WQ], wq_val[WQ], wq_head, wq_tail;
static volatile uint8_t ts_ptr, ts_first;
static uint8_t snapshot[REG_COUNT];          /* coherent copy for 16-bit reads */

ISR(TWI0_TWIS_vect)
{
    uint8_t s = TWI0.SSTATUS;
    if (s & TWI_APIF_bm) {
        if (s & TWI_AP_bm) { ts_first = 1; TWI0.SCTRLB = TWI_SCMD_RESPONSE_gc; }
        else               { TWI0.SCTRLB = TWI_SCMD_COMPTRANS_gc; }       /* stop */
    } else if (s & TWI_DIF_bm) {
        if (s & TWI_DIR_bm) {                                              /* host reads */
            if (!ts_first && (s & TWI_RXACK_bm)) { TWI0.SCTRLB = TWI_SCMD_COMPTRANS_gc; return; }
            TWI0.SDATA = ts_ptr < REG_COUNT ? snapshot[ts_ptr] : 0xFF;
            ts_ptr++;
            ts_first = 0;
            TWI0.SCTRLB = TWI_SCMD_RESPONSE_gc;
        } else {                                                           /* host writes */
            uint8_t d = TWI0.SDATA;
            if (ts_first) { ts_ptr = d; ts_first = 0; }
            else {
                uint8_t n = (uint8_t)((wq_head + 1) % WQ);
                if (n != wq_tail) { wq_reg[wq_head] = ts_ptr; wq_val[wq_head] = d; wq_head = n; }
                ts_ptr++;
            }
            TWI0.SCTRLB = TWI_SCMD_RESPONSE_gc;
        }
    }
}

static void twi_client_on(void)
{
    TWI0.MCTRLA = 0;
    TWI0.SADDR = UPS_I2C_ADDR << 1;
    TWI0.SCTRLA = TWI_DIEN_bm | TWI_APIEN_bm | TWI_PIEN_bm | TWI_ENABLE_bm;
}

/* ---------------- I2C host (polled, with timeouts) ------------------------ */
static uint8_t host_wait(uint8_t mask)
{
    for (uint16_t i = 0; i < 2000; i++) {
        uint8_t s = TWI0.MSTATUS;
        if (s & (TWI_ARBLOST_bm | TWI_BUSERR_bm)) return 0;
        if (s & mask) return !(s & TWI_RXACK_bm) || (mask & TWI_RIF_bm);
    }
    return 0;
}

static void twi_host_on(void)
{
    TWI0.SCTRLA = 0;
    TWI0.MBAUD = (uint8_t)(F_CPU / (2UL * 100000UL) - 5);   /* ~100 kHz */
    TWI0.MCTRLA = TWI_ENABLE_bm;
    TWI0.MSTATUS = TWI_BUSSTATE_IDLE_gc;
}

static uint8_t i2c_write(uint8_t a, uint8_t r, const uint8_t *d, uint8_t n)
{
    uint8_t ok;
    TWI0.MADDR = a << 1;
    ok = host_wait(TWI_WIF_bm);
    if (ok) { TWI0.MDATA = r; ok = host_wait(TWI_WIF_bm); }
    while (ok && n--) { TWI0.MDATA = *d++; ok = host_wait(TWI_WIF_bm); }
    TWI0.MCTRLB = TWI_MCMD_STOP_gc;
    return ok;
}

static uint8_t i2c_read(uint8_t a, uint8_t r, uint8_t *d, uint8_t n)
{
    uint8_t ok;
    TWI0.MADDR = a << 1;
    ok = host_wait(TWI_WIF_bm);
    if (ok) { TWI0.MDATA = r; ok = host_wait(TWI_WIF_bm); }
    if (ok) { TWI0.MADDR = (a << 1) | 1; ok = host_wait(TWI_RIF_bm); }
    while (ok && n) {
        *d++ = TWI0.MDATA;
        if (--n) { TWI0.MCTRLB = TWI_MCMD_RECVTRANS_gc; ok = host_wait(TWI_RIF_bm); }
    }
    TWI0.MCTRLB = TWI_ACKACT_NACK_gc | TWI_MCMD_STOP_gc;
    return ok;
}

/* local-bus housekeeping while the Pi is off (every 10 s, or on alert/RTC) */
static void local_bus_service(uint8_t urgent)
{
    static uint16_t div;
    uint8_t b[2];
    if (++div < (urgent ? 32 : 640)) return;   /* 10 s, or 0.5 s while an alert is pending */
    div = 0;
    /* BQ25895: watchdog off (REG07 = 0x8D: EN_TERM, 12 h timer), keep ILIM pin
     * enabled (REG00 bit6 default) so the Type-C advertisement limits input.  */
    b[0] = 0x8D; i2c_write(ADDR_BQ25895, 0x07, b, 1);
    /* MAX17048: SOC (REG 0x04 MSB = %), clear ALRT bit in CONFIG (0x0C) */
    if (i2c_read(ADDR_MAX17048, 0x04, b, 2)) gauge_soc = b[0] > 100 ? 100 : b[0];
    else gauge_soc = 0xFF;
    if (i2c_read(ADDR_MAX17048, 0x0C, b, 2) && (b[1] & 0x20)) {
        b[1] &= (uint8_t)~0x20; i2c_write(ADDR_MAX17048, 0x0C, b, 2);
    }
    /* PCF85063A: clear AF (Control_2 bit6), keep AIE so the next alarm wakes us */
    if (i2c_read(ADDR_PCF85063, 0x01, b, 1) && (b[0] & 0x40)) {
        b[0] &= (uint8_t)~0x40; i2c_write(ADDR_PCF85063, 0x01, b, 1);
    }
}

/* ---------------- ADC ----------------------------------------------------- */
static uint16_t adc_acc8(uint8_t ch)          /* returns 0..8184, VREF 2.5 V */
{
    ADC0.MUXPOS = ch;
    ADC0.COMMAND = ADC_STCONV_bm;
    while (!(ADC0.INTFLAGS & ADC_RESRDY_bm)) {}
    return ADC0.RES;
}

static void read_analog(ups_in_t *in)
{
    VREF.CTRLA = VREF_ADC0REFSEL_2V5_gc;
    ADC0.CTRLB = ADC_SAMPNUM_ACC8_gc;
    ADC0.CTRLC = ADC_PRESC_DIV16_gc | ADC_REFSEL_INTREF_gc | ADC_SAMPCAP_bm;
    ADC0.SAMPCTRL = 31;                         /* 235k source (C17 holds it) */
    ADC0.CTRLD = ADC_INITDLY_DLY32_gc;          /* VREF start-up (~25 us) before the 1st sample */
    ADC0.CTRLA = ADC_ENABLE_bm;
    (void)adc_acc8(ADC_MUXPOS_AIN1_gc);         /* first conversion after enable */
    /* VBAT = code/8184*2.5*2 ; VBUS = code/8184*2.5*127/27 ; IOUT = code/8184*2.5/0.1654 */
    in->vbat_mv = (uint16_t)((uint32_t)adc_acc8(ADC_MUXPOS_AIN1_gc) * 5000UL / 8184UL);
    in->vbus_mv = (uint16_t)((uint32_t)adc_acc8(ADC_MUXPOS_AIN2_gc) * 11759UL / 8184UL);
    in->iout_ma = (uint16_t)((uint32_t)adc_acc8(ADC_MUXPOS_AIN3_gc) * 15115UL / 8184UL);
    ADC0.CTRLA = 0;
}

/* ---------------- GPIO ---------------------------------------------------- */
static void gpio_init(void)
{
    PORTA.DIR = PIN4_bm | PIN5_bm | PIN6_bm | PIN7_bm;
    PORTA.PIN1CTRL = PORT_ISC_INPUT_DISABLE_gc;
    PORTA.PIN2CTRL = PORT_ISC_INPUT_DISABLE_gc;
    PORTA.PIN3CTRL = PORT_ISC_INPUT_DISABLE_gc;
    PORTB.OUTCLR = PIN2_bm | PIN4_bm | PIN5_bm;
    PORTB.DIR = PIN2_bm | PIN4_bm | PIN5_bm;
    PORTC.OUTCLR = PIN0_bm | PIN4_bm;           /* SHDN_REQ low; HOST_INT released */
    PORTC.DIR = PIN0_bm;
}

static void set_pin(PORT_t *p, uint8_t bm, uint8_t v) { if (v) p->OUTSET = bm; else p->OUTCLR = bm; }

static void apply(const ups_out_t *o)
{
    static uint8_t host_mode = 2;
    set_pin(&PORTB, PIN2_bm, o->boost_en);
    set_pin(&PORTB, PIN4_bm, o->ilim_1a5);
    set_pin(&PORTB, PIN5_bm, o->ilim_3a);
    set_pin(&PORTC, PIN0_bm, o->shdn_req);
    if (o->host_int) PORTC.DIRSET = PIN4_bm; else PORTC.DIRCLR = PIN4_bm;   /* open drain */
    PORTA.OUT = (PORTA.OUT & 0x0F) | (uint8_t)(o->leds << 4);
    /* RP flags: pull-ups only while the STUSB4500L is powered (no back-feeding) */
    PORTB.PIN6CTRL = o->rp_pullups ? PORT_PULLUPEN_bm : 0;
    PORTB.PIN7CTRL = o->rp_pullups ? PORT_PULLUPEN_bm : 0;
    if (o->i2c_host != host_mode) {
        host_mode = o->i2c_host;
        if (host_mode) twi_host_on(); else twi_client_on();
    }
}

static void read_digital(ups_in_t *in)
{
    uint8_t pb = PORTB.IN, pc = PORTC.IN;
    in->btn = (pb & PIN3_bm) != 0;
    in->rp_1a5 = !(pb & PIN6_bm);
    in->rp_3a = !(pb & PIN7_bm);
    in->pi_alive = (pc & PIN1_bm) != 0;
    in->rtc_int = !(pc & PIN2_bm);
    in->efuse_flt = !(pc & PIN3_bm);
    in->alert = !(pc & PIN5_bm);
}

ISR(RTC_PIT_vect)
{
    RTC.PITINTFLAGS = RTC_PI_bm;
    tick = 1;
}

int main(void)
{
    ups_in_t in = {0};
    uint8_t frac = 0, slow = 0;

    _PROTECTED_WRITE(WDT.CTRLA, WDT_PERIOD_1KCLK_gc);      /* 1 s hardware watchdog */
    gpio_init();
    ups_init(&ups);

    while (RTC.STATUS) {}
    RTC.CLKSEL = RTC_CLKSEL_INT32K_gc;
    while (RTC.PITSTATUS) {}
    RTC.PITINTCTRL = RTC_PI_bm;
    RTC.PITCTRLA = RTC_PERIOD_CYC512_gc | RTC_PITEN_bm;     /* 64 Hz */
    twi_client_on();
    sei();

    for (;;) {
        wdt_reset();
        /* STANDBY while 5V is off (uA budget); IDLE while the Pi may talk to us */
        set_sleep_mode(ups.out.boost_en ? SLEEP_MODE_IDLE : SLEEP_MODE_STANDBY);
        while (!tick) { sleep_mode(); }
        tick = 0;

        /* 15.625 ms per tick: alternate 15/16 ms so the logic clock stays exact */
        uint16_t dt = (frac = (uint8_t)((frac + 5) & 7)) < 5 ? 16 : 15;

        read_digital(&in);
        /* analog every tick when active, every 16th tick (4 Hz) when idle */
        if (ups.out.fast_tick || ++slow >= 16) { slow = 0; read_analog(&in); }
        in.soc_gauge = ups.out.i2c_host ? gauge_soc : 0xFF;

        while (wq_tail != wq_head) {               /* apply queued I2C writes */
            ups_reg_write(&ups, wq_reg[wq_tail], wq_val[wq_tail]);
            wq_tail = (uint8_t)((wq_tail + 1) % WQ);
        }
        ups_step(&ups, &in, dt);
        apply(&ups.out);
        ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
            for (uint8_t i = 0; i < REG_COUNT; i++) snapshot[i] = ups.reg[i];
        }
        if (ups.out.i2c_host) local_bus_service(in.rtc_int || in.alert);
    }
}
