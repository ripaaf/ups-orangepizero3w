#!/usr/bin/env python3
"""
OPI3W UPS Rev B - Orange Pi side daemon and control tool.

    opi_ups.py daemon            run the handshake daemon (systemd: opi-ups.service)
    opi_ups.py status [--json]   print the UPS state
    opi_ups.py shutdown          graceful shutdown now, then 5V is cut
    opi_ups.py cycle             graceful shutdown, 5V off 5 s, power on again
    opi_ups.py set KEY VALUE     KEY: auto_on_usb auto_restart btn_shutdown rtc_wake (0/1),
                                 lowbat_mv restart_mv powerloss_s wdt_s off_delay_s
    opi_ups.py halt-notify       (used by the systemd-shutdown hook on poweroff)

Hardware contract (see firmware/ups_logic.h):
    header pin 13  PI_ALIVE      Pi -> UPS, driven high by this daemon while the OS runs
    header pin 11  PI_SHDN_REQ   UPS -> Pi, high = please shut down
    header pin  7  PI_UPS_INT_N  UPS -> Pi, low  = something changed (optional)
    I2C pins 3/5   UPS supervisor at 0x57 (also BQ25895 0x6A, MAX17048 0x36,
                   STUSB4500L 0x28, PCF85063A 0x51 on the same bus)

Only the Python standard library is used: I2C through /dev/i2c-N ioctl, GPIO
through libgpiod's python binding (v1 or v2 API) if present, else the gpioset /
gpiomon command line tools.  Configure bus and GPIO lines in /etc/opi-ups.conf.
"""
import argparse, configparser, fcntl, json, os, signal, subprocess, sys, syslog, threading, time

CONF = "/etc/opi-ups.conf"
DEFAULTS = {
    "i2c_bus": "1",            # bus wired to header pins 3/5 (check: i2cdetect -l)
    "addr": "0x57",
    "gpiochip": "gpiochip0",
    "alive_line": "",          # line offset or name of header pin 13 (gpioinfo / gpiofind)
    "shdn_line": "",           # header pin 11
    "int_line": "",            # header pin 7 (optional)
    "wdt_s": "30",             # 0 disables the hang watchdog
    "poll_s": "5",
}
REG = dict(ID=0x00, VERSION=0x01, STATE=0x02, FLAGS=0x03, VBAT=0x04, VBUS=0x06, IOUT=0x08, SOC=0x0A,
           ILIM=0x0B, LAST_OFF=0x0C, SHDN_REASON=0x0D, CMD=0x10, CFG=0x11, LOWBAT=0x12, PWRLOSS_S=0x13,
           WDT_S=0x14, WDT_KICK=0x15, OFF_DELAY_S=0x16, RESTART_MV=0x17)
CMD = dict(shutdown=0xA5, cycle=0xC3, halt_notify=0xB2, clear_fault=0x5A, detach=0x3C)
STATES = ["OFF", "BOOTING", "RUNNING", "SHUTDOWN_REQUESTED", "HALT_WAIT", "POWER_CYCLE", "FAULT"]
REASONS = ["none", "button", "low-battery", "critical-battery", "power-loss", "host-command",
           "host-halt", "watchdog", "forced", "efuse-fault"]
ILIM = ["0.5 A (default USB)", "1.5 A (Type-C)", "3.0 A (Type-C)", "no input"]
FLAGS = ["usb", "charging", "low_battery", "efuse_fault", "pi_alive", "shutdown_request", "alert", "output_on"]
CFG_BITS = dict(auto_on_usb=0x01, auto_restart=0x02, btn_shutdown=0x04, rtc_wake=0x08)

# ----------------------------------------------------------------- I2C
I2C_SLAVE = 0x0703

class UpsI2C:
    def __init__(self, bus, addr):
        self.path, self.addr = "/dev/i2c-%d" % bus, addr
        self.lock = threading.Lock()

    def _io(self, fn):
        with self.lock:
            fd = os.open(self.path, os.O_RDWR)
            try:
                fcntl.ioctl(fd, I2C_SLAVE, self.addr)
                return fn(fd)
            finally:
                os.close(fd)

    def read(self, reg, n=1):
        def f(fd):
            os.write(fd, bytes([reg]))
            return os.read(fd, n)
        for _ in range(3):
            try:
                return self._io(f)
            except OSError:
                time.sleep(0.05)
        raise OSError("UPS not answering on %s @0x%02x" % (self.path, self.addr))

    def write(self, reg, val):
        for _ in range(3):
            try:
                return self._io(lambda fd: os.write(fd, bytes([reg, val & 0xFF])))
            except OSError:
                time.sleep(0.05)
        raise OSError("UPS write failed")

    def status(self):
        r = self.read(0, 0x18)
        u16 = lambda i: r[i] | (r[i + 1] << 8)
        return dict(id=r[0], fw="%d.%d" % (r[1] >> 4, r[1] & 15),
                    state=STATES[r[2]] if r[2] < len(STATES) else r[2],
                    flags={n: bool(r[3] >> i & 1) for i, n in enumerate(FLAGS)},
                    vbat_mv=u16(4), vbus_mv=u16(6), iout_ma=u16(8), soc_pct=r[10],
                    input_limit=ILIM[r[11]] if r[11] < 4 else r[11],
                    last_off=REASONS[r[12]] if r[12] < len(REASONS) else r[12],
                    shutdown_reason=REASONS[r[13]] if r[13] < len(REASONS) else r[13],
                    config={k: bool(r[0x11] & b) for k, b in CFG_BITS.items()},
                    lowbat_mv=r[0x12] * 20, powerloss_s=r[0x13], wdt_s=r[0x14], off_delay_s=r[0x16],
                    restart_mv=r[0x17] * 20)

# ----------------------------------------------------------------- GPIO
class Gpio:
    """PI_ALIVE output + edge watching on PI_SHDN_REQ (/ PI_UPS_INT_N)."""
    def __init__(self, chip, alive, shdn, intr):
        self.chip, self.alive, self.shdn, self.intr = chip, alive, shdn, intr
        self.impl, self.proc = None, None
        try:
            import gpiod
            self.gpiod = gpiod
            self.impl = "v2" if hasattr(gpiod, "request_lines") else "v1"
        except ImportError:
            self.impl = "cli"

    def _off(self, l):
        return int(l) if str(l).isdigit() else l

    def start(self):
        if self.impl == "v2":
            g = self.gpiod
            cfg = {self._off(self.alive): g.LineSettings(direction=g.line.Direction.OUTPUT,
                                                          output_value=g.line.Value.ACTIVE),
                   self._off(self.shdn): g.LineSettings(direction=g.line.Direction.INPUT,
                                                         edge_detection=g.line.Edge.RISING)}
            self.req = g.request_lines("/dev/" + self.chip, consumer="opi-ups", config=cfg)
        elif self.impl == "v1":
            g = self.gpiod
            c = g.Chip(self.chip)
            self.l_alive = c.find_line(self.alive) if not str(self.alive).isdigit() else c.get_line(int(self.alive))
            self.l_shdn = c.find_line(self.shdn) if not str(self.shdn).isdigit() else c.get_line(int(self.shdn))
            self.l_alive.request(consumer="opi-ups", type=g.LINE_REQ_DIR_OUT, default_vals=[1])
            self.l_shdn.request(consumer="opi-ups", type=g.LINE_REQ_DIR_IN)
        else:   # gpioset keeps the line driven while the process lives
            self.proc = subprocess.Popen(["gpioset", "--mode=signal", self.chip, "%s=1" % self.alive])

    def shutdown_requested(self):
        if self.impl == "v2":
            return self.req.get_value(self._off(self.shdn)) == self.gpiod.line.Value.ACTIVE
        if self.impl == "v1":
            return self.l_shdn.get_value() == 1
        out = subprocess.run(["gpioget", self.chip, str(self.shdn)], capture_output=True, text=True).stdout
        return out.strip() == "1"

    def stop(self):
        """release PI_ALIVE: the 100k pull-down on the UPS takes it low"""
        try:
            if self.impl == "v2": self.req.release()
            elif self.impl == "v1": self.l_alive.release(); self.l_shdn.release()
            elif self.proc: self.proc.terminate()
        except Exception:
            pass

# ----------------------------------------------------------------- daemon
def log(msg, prio=syslog.LOG_INFO):
    syslog.syslog(prio, msg)
    print(msg, flush=True)

def daemon(cfg, ups):
    syslog.openlog("opi-ups")
    if not cfg["alive_line"] or not cfg["shdn_line"]:
        log("alive_line / shdn_line not set in %s - running without the GPIO handshake" % CONF, syslog.LOG_WARNING)
        gpio = None
    else:
        gpio = Gpio(cfg["gpiochip"], cfg["alive_line"], cfg["shdn_line"], cfg["int_line"])
        gpio.start()
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *a: stop.set())
    signal.signal(signal.SIGINT, lambda *a: stop.set())
    wdt = int(cfg["wdt_s"])
    try:
        ups.write(REG["WDT_KICK"], 1)            # kick first, then arm (firmware pauses wdt while ALIVE is low)
        ups.write(REG["WDT_S"], wdt)
    except OSError as e:
        log("UPS not reachable: %s" % e, syslog.LOG_ERR)
    last = {}
    poll = float(cfg["poll_s"])
    while not stop.is_set():
        try:
            if wdt: ups.write(REG["WDT_KICK"], 1)
            s = ups.status()
            key = (s["state"], s["flags"]["usb"], s["flags"]["low_battery"], s["input_limit"])
            if key != last.get("key"):
                log("UPS %s, USB %s (%s), battery %.2f V %d%%, output %d mA" % (
                    s["state"], "on" if s["flags"]["usb"] else "off", s["input_limit"],
                    s["vbat_mv"] / 1000, s["soc_pct"], s["iout_ma"]))
                if s["flags"]["usb"] and s["input_limit"].startswith("0.5"):
                    log("weak USB source (0.5 A): the Pi will drain the battery; use a 5V/3A USB-C supply",
                        syslog.LOG_WARNING)
                last["key"] = key
            if s["state"] == "SHUTDOWN_REQUESTED" or (gpio and gpio.shutdown_requested()):
                log("UPS requests shutdown (%s) - powering off" % s["shutdown_reason"], syslog.LOG_WARNING)
                subprocess.run(["systemctl", "poweroff"])
                break
        except OSError as e:
            log(str(e), syslog.LOG_ERR)
        stop.wait(poll)
    # stopped during poweroff/reboot: keep the handshake (the halt-notify hook tells the
    # UPS when the kernel is done).  Stopped by hand: detach, so the UPS does not take
    # the falling PI_ALIVE for a halted system and cut the power 2 minutes later.
    state = subprocess.run(["systemctl", "is-system-running"], capture_output=True, text=True).stdout.strip()
    if state != "stopping":
        try:
            ups.write(REG["CMD"], CMD["detach"])
            log("daemon stopped: UPS detached (plain UPS mode)")
        except OSError:
            pass
    if gpio: gpio.stop()

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["daemon", "status", "shutdown", "cycle", "set", "halt-notify", "clear-fault"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    cp = configparser.ConfigParser()
    cp.read_dict({"ups": DEFAULTS})
    cp.read(CONF)
    cfg = cp["ups"]
    ups = UpsI2C(int(cfg["i2c_bus"]), int(cfg["addr"], 0))

    if a.cmd == "daemon":
        daemon(cfg, ups)
    elif a.cmd == "status":
        s = ups.status()
        if a.json: print(json.dumps(s, indent=1))
        else:
            for k, v in s.items(): print("%-16s %s" % (k, v))
    elif a.cmd in ("shutdown", "cycle", "clear-fault"):
        ups.write(REG["CMD"], CMD[a.cmd.replace("-", "_")])
        print("sent", a.cmd)
    elif a.cmd == "halt-notify":
        ups.write(REG["CMD"], CMD["halt_notify"])
    elif a.cmd == "set":
        k, v = a.args[0], int(a.args[1], 0)
        if k in CFG_BITS:
            cur = ups.read(REG["CFG"])[0]
            ups.write(REG["CFG"], (cur | CFG_BITS[k]) if v else (cur & ~CFG_BITS[k]))
        elif k in ("lowbat_mv", "restart_mv"):
            ups.write(REG["LOWBAT" if k == "lowbat_mv" else "RESTART_MV"], v // 20)
        elif k in ("powerloss_s", "wdt_s", "off_delay_s"):
            ups.write(REG[dict(powerloss_s="PWRLOSS_S", wdt_s="WDT_S", off_delay_s="OFF_DELAY_S")[k]], v)
        else:
            sys.exit("unknown key " + k)
        print("ok")

if __name__ == "__main__":
    main()
