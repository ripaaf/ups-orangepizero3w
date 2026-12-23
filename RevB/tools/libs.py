"""Load KiCad symbols (from .kicad_sym libraries or a schematic's lib_symbols), flatten 'extends'."""
import copy, os
from sexp import parse, find, findall, Sym

KISYM = "C:/Program Files/KiCad/9.0/share/kicad/symbols"
_cache = {}

def load_lib(path):
    if path not in _cache:
        _cache[path] = parse(open(path, encoding="utf8").read())
    return _cache[path]

def _symbols(lib):
    return {s[1]: s for s in findall(lib, "symbol")}

def get_symbol(path, name):
    lib = load_lib(path)
    syms = _symbols(lib)
    s = copy.deepcopy(syms[name])
    ext = find(s, "extends")
    if ext:
        parent = get_symbol(path, ext[1])
        # take parent body, override props from child
        out = copy.deepcopy(parent)
        out[1] = name
        props = {p[1]: p for p in findall(s, "property")}
        newbody = []
        for x in out:
            if isinstance(x, list) and x and x[0] == "property" and x[1] in props:
                newbody.append(props.pop(x[1]))
            elif isinstance(x, list) and x and x[0] == "symbol":
                # rename sub-units parent_N_M -> name_N_M
                sub = copy.deepcopy(x)
                suffix = sub[1][len(ext[1]):]
                sub[1] = name + suffix
                newbody.append(sub)
            else:
                newbody.append(x)
        # remaining child props go before first sub symbol
        idx = next(i for i, x in enumerate(newbody) if isinstance(x, list) and x and x[0] == "symbol")
        for p in props.values():
            newbody.insert(idx, p); idx += 1
        s = newbody
    return s

def std(libname, name):
    return get_symbol(os.path.join(KISYM, libname + ".kicad_sym"), name)

def pins(sym):
    """Return list of dicts: number,name,type,x,y,angle,length,unit (unit 0 = common)."""
    out = []
    for sub in findall(sym, "symbol"):
        parts = sub[1].rsplit("_", 2)
        unit = int(parts[-2])
        for p in findall(sub, "pin"):
            at = find(p, "at")
            out.append(dict(number=find(p, "number")[1], name=find(p, "name")[1], type=str(p[1]),
                            x=float(at[1]), y=float(at[2]), angle=float(at[3]) if len(at) > 3 else 0.0,
                            length=float(find(p, "length")[1]), unit=unit,
                            hidden=any(isinstance(z, Sym) and z == "hide" for z in p) or (find(p,"hide") is not None and find(p,"hide")[1]=="yes")))
    return out
