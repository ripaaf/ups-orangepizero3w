import sys
from libs import std, pins, get_symbol
for spec in sys.argv[1:]:
    if ":" in spec:
        lib, name = spec.split(":", 1); s = std(lib, name)
    else:
        path, name = spec.split("|"); s = get_symbol(path, name)
    print("==", spec)
    for p in sorted(pins(s), key=lambda p: (p["unit"], p["number"])):
        print("  %s %-14s %-14s u%d (%.2f,%.2f,%d)%s" % (p["number"], p["name"], p["type"], p["unit"], p["x"], p["y"], p["angle"], " H" if p["hidden"] else ""))
