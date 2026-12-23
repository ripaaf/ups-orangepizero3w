import sys
from sexp import parse, find, findall, dump
from libs import pins
sch = parse(open(sys.argv[1], encoding="utf8").read())
ls = find(sch, "lib_symbols")
for s in findall(ls, "symbol"):
    print("==", s[1], [p[2] for p in findall(s,"property") if p[1] in ("Footprint",)])
    if any(k in s[1] for k in ("BQ25895","STUSB","TPS61088","TPS2594","MAX17048","STL9P","ESDA","Conn_02x20","USB_C","JST","Battery","Conn_01x03","Jumper","SW_","B3U","L_","XGL","IHLP")):
        for p in sorted(pins(s), key=lambda p:(p["unit"],p["number"])):
            print("   %s %-14s %-13s u%d (%.2f,%.2f,%d)%s" % (p["number"],p["name"],p["type"],p["unit"],p["x"],p["y"],p["angle"]," H" if p["hidden"] else ""))
