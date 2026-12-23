"""Export the KiCad netlist and verify it matches design.py exactly."""
import re, subprocess, sys, os, collections
import design as D
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
K = "C:/Program Files/KiCad/9.0/bin/kicad-cli.exe"
out = os.path.join(ROOT, "build", "netlist.net"); os.makedirs(os.path.dirname(out), exist_ok=True)
subprocess.run([K, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", out,
                os.path.join(ROOT, D.PROJECT + ".kicad_sch")], check=True, capture_output=True)
t = open(out, encoding="utf8").read()
got = {}
for name, body in re.findall(r'\(net\s+\(code "?\d+"?\)\s+\(name "([^"]*)"\)(.*?)\)\s*(?=\(net\s|\)\s*\)\s*$)', t, re.S):
    for ref, pin in re.findall(r'\(node\s+\(ref "([^"]+)"\)\s+\(pin "([^"]+)"\)', body):
        got[(ref, pin)] = name.lstrip("/")
errors = 0
want_nets = collections.defaultdict(set)
for p in D.PARTS:
    for pin, net in p["pins"].items():
        want_nets[net].add((p["ref"], pin))
# group by kicad net and compare partition
got_nets = collections.defaultdict(set)
for k, n in got.items():
    got_nets[n].add(k)
for net, members in want_nets.items():
    names = {got.get(m) for m in members}
    if len(names) != 1 or None in names:
        print("SPLIT/MISSING net", net, names); errors += 1; continue
    kn = names.pop()
    extra = got_nets[kn] - members
    if extra:
        print("EXTRA members on", net, "->", sorted(extra)); errors += 1
    if kn.split("/")[-1] != net:
        print("name differs", net, kn); errors += 1
for p in D.PARTS:
    for pin in p["nc"]:
        n = got.get((p["ref"], pin), "")
        if n and not n.startswith("unconnected"):
            print("NC pin connected", p["ref"], pin, n); errors += 1
# polarity of every part that is destroyed (or dead) when reversed: pin -> net suffix
POLARITY = {"J2": {"1": "GND", "2": "BAT_CONN"},                       # AMASS XT30: pad 1 "-", pad 2 "+"
            "J6": {"1": "5V_OUT", "2": "GND"}, "D3": {"1": "VBUS_RAW", "2": "GND"},
            "D1": {"C": "CC1", "A": "GND"}, "D2": {"C": "CC2", "A": "GND"},
            "D4": {"1": "CHG_STAT_N"}, **{"D%d" % i: {"1": "GND"} for i in range(5, 10)},   # LED pad 1 = cathode
            "Q1": {"1": "VBUS_RAW", "5": "VBUS"}, "U6": {"1": "GND", "2": "3V3_AON", "3": "SYS"}}
for ref, pins in POLARITY.items():
    for pin, net in pins.items():
        n = got.get((ref, pin), "?").split("/")[-1]
        if n != net:
            print("POLARITY", ref, pin, n, "expected", net); errors += 1
print("parts:", len(D.PARTS), "nets:", len(want_nets), "errors:", errors)
sys.exit(1 if errors else 0)
