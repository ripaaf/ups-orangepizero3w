"""Tiny ctypes wrapper around KiCad's bundled ngspice.dll (shared-library API)."""
import ctypes, os, numpy as np
DLLDIR = "C:/Program Files/KiCad/9.0/bin"
os.add_dll_directory(DLLDIR)
_lib = ctypes.CDLL(os.path.join(DLLDIR, "ngspice.dll"))
_out = []
SendChar = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)
SendStat = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)
ControlledExit = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_bool, ctypes.c_bool, ctypes.c_int, ctypes.c_void_p)
@SendChar
def _sc(s, i, p):
    _out.append(s.decode(errors="replace")); return 0
@SendStat
def _ss(s, i, p): return 0
@ControlledExit
def _ce(a, b, c, d, p): return 0
_lib.ngSpice_Init(_sc, _ss, _ce, None, None, None, None)

class vector_info(ctypes.Structure):
    _fields_ = [("v_name", ctypes.c_char_p), ("v_type", ctypes.c_int), ("v_flags", ctypes.c_short),
                ("v_realdata", ctypes.POINTER(ctypes.c_double)), ("v_compdata", ctypes.c_void_p), ("v_length", ctypes.c_int)]
_lib.ngGet_Vec_Info.restype = ctypes.POINTER(vector_info)
_lib.ngSpice_CurPlot.restype = ctypes.c_char_p
_lib.ngSpice_AllVecs.restype = ctypes.POINTER(ctypes.c_char_p)

def cmd(c):
    _lib.ngSpice_Command(c.encode())

def run(netlist):
    """Load a netlist string, run it, return dict of real vectors of the current plot."""
    del _out[:]
    cmd("destroy all")
    lines = [l for l in netlist.strip().splitlines()]
    arr = (ctypes.c_char_p * (len(lines) + 1))(*[l.encode() for l in lines], None)
    _lib.ngSpice_Circ(arr)
    cmd("run")
    plot = _lib.ngSpice_CurPlot().decode()
    names = _lib.ngSpice_AllVecs(plot.encode())
    res = {}
    i = 0
    while names[i]:
        n = names[i].decode(); i += 1
        vi = _lib.ngGet_Vec_Info(("%s.%s" % (plot, n)).encode()).contents
        if vi.v_realdata:
            res[n.lower()] = np.ctypeslib.as_array(vi.v_realdata, shape=(vi.v_length,)).copy()
        elif vi.v_compdata:
            a = np.ctypeslib.as_array(ctypes.cast(vi.v_compdata, ctypes.POINTER(ctypes.c_double)), shape=(vi.v_length * 2,)).copy()
            res[n.lower()] = a[0::2] + 1j * a[1::2]
    return res

def log():
    return "".join(x + "\n" for x in _out)
