"""
Images for the README (docs/images): 3D renders, copper layers, schematic pages.
    python tools/render_docs.py          needs pymupdf + pillow

KiCad has no 3D model for five of the parts. The renders use a temporary copy of the board in
which those parts get stand-in shapes (J1: a similar GCT connector; J2, F1, U3, U8: simple
solids). The real board file is not changed.
"""
import os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import pymupdf
from PIL import Image

PRJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = r"C:/Program Files/KiCad/9.0/bin/kicad-cli.exe"
OUT = os.path.join(PRJ, "docs", "images")
BOARD = "OPI3W_UPS_RevB.kicad_pcb"

# ---- stand-in 3D shapes (VRML, KiCad unit = 0.1 inch, y up) ---------------------------
def prism(outline, z0, z1, rgb, hole=None, shine=0.3):
    """extruded polygon (mm, counter-clockwise); hole = inner outline with the same point count"""
    k, n = 1 / 2.54, len(outline)
    rings = [(outline, z0), (outline, z1)] + ([(hole, z0), (hole, z1)] if hole else [])
    pts = ", ".join("%.4f %.4f %.4f" % (x * k, y * k, z * k) for r, z in rings for x, y in r)
    faces = []
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, n + j, n + i))
        if hole:
            faces += [(2*n + j, 2*n + i, 3*n + i, 3*n + j), (n + i, n + j, 3*n + j, 3*n + i), (j, i, 2*n + i, 2*n + j)]
    if not hole:
        faces += [tuple(range(n, 2 * n)), tuple(reversed(range(n)))]
    idx = ", ".join(", ".join(map(str, f)) + ", -1" for f in faces)
    return ("Shape { appearance Appearance { material Material { diffuseColor %g %g %g specularColor %g %g %g shininess %g } }\n"
            " geometry IndexedFaceSet { solid FALSE convex FALSE coord Coordinate { point [ %s ] } coordIndex [ %s ] } }\n"
            % (*rgb, shine, shine, shine, shine, pts, idx))

def box(x0, y0, x1, y1, z0, z1, rgb, **k):
    return prism([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], z0, z1, rgb, **k)

YELLOW, GOLD, METAL, BLACK = (.93, .72, .05), (.85, .65, .25), (.75, .75, .75), (.12, .12, .12)
def circle(cx, r, n=20):
    from math import cos, sin, pi
    return [(cx + r * cos(2 * pi * i / n), r * sin(2 * pi * i / n)) for i in range(n)]
xt_out = [(-2.6, -1.3), (-0.9, -2.6), (7.6, -2.6), (7.6, 2.6), (-0.9, 2.6), (-2.6, 1.3)]
xt_in = [(-1.9, -1.0), (-0.6, -1.9), (6.9, -1.9), (6.9, 1.9), (-0.6, 1.9), (-1.9, 1.0)]
SHAPES = {
    "J2": prism(xt_out, 0, 2.5, YELLOW) + prism(xt_out, 2.5, 9.0, YELLOW, hole=xt_in)
          + "".join(prism(circle(x, 1.0), 2.5, 8.0, GOLD, shine=.8) for x in (0, 5)),
    "F1": box(-2.3, -1.6, 2.3, 1.6, 0, .75, (.85, .85, .8)) + box(-3.15, -1.6, -2.3, 1.6, 0, .8, METAL, shine=.8)
          + box(2.3, -1.6, 3.15, 1.6, 0, .8, METAL, shine=.8),
    "U3": box(-1, -1, 1, 1, 0, .75, BLACK),
    "U8": box(-1.3, -1.3, 1.3, 1.3, 0, .75, BLACK),
}
USB = "${KICAD9_3DMODEL_DIR}/Connector_USB.3dshapes/USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal.step"

def render_board(tmp):
    text = open(os.path.join(PRJ, BOARD), encoding="utf8").read()
    parts = text.split("\n\t(footprint ")
    swapped = set()
    for i, b in enumerate(parts):
        ref = re.search(r'"Reference" "([^"]+)"', b) if i else None
        ref = ref and ref.group(1)
        if ref in SHAPES:
            f = os.path.join(tmp, ref + ".wrl")
            open(f, "w").write("#VRML V2.0 utf8\n" + SHAPES[ref])
            new = f.replace("\\", "/")
        elif ref == "J1":
            new = USB
        else:
            continue
        parts[i], n = re.subn(r'\(model "[^"]+"', lambda m: '(model "%s"' % new, b, count=1)
        assert n == 1, ref
        swapped.add(ref)
    assert swapped == set(SHAPES) | {"J1"}, swapped
    text = "\n\t(footprint ".join(parts).replace("${KIPRJMOD}", PRJ.replace("\\", "/"))
    p = os.path.join(tmp, BOARD)
    open(p, "w", encoding="utf8").write(text)
    return p

def trim(path, pad=20):
    im = Image.open(path).convert("RGBA")
    a = im.getchannel("A").point(lambda v: 255 if v > 200 else 0)      # board only, not its shadow
    x0, y0, x1, y1 = a.getbbox()
    assert x0 > 0 and y0 > 0 and x1 < im.width and y1 < im.height, "board cropped in " + path
    im = im.crop((max(0, x0 - pad), max(0, y0 - pad), min(im.width, x1 + pad), min(im.height, y1 + pad)))
    im.save(path, optimize=True)

def render(job):
    board, name, args = job
    f = os.path.join(OUT, name + ".png")
    r = subprocess.run([CLI, "pcb", "render", "--quality", "high", "--background", "transparent", "--width", "1800",
                        "--height", "1300", *args, "-o", f, board], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    trim(f)

def layer(job):
    tmp, name, l = job
    svg = os.path.join(tmp, name + ".svg")
    subprocess.run([CLI, "pcb", "export", "svg", "--layers", l + ",Edge.Cuts", "--mode-single", "--page-size-mode", "2",
                    "--exclude-drawing-sheet", "-o", svg, os.path.join(PRJ, BOARD)], capture_output=True, check=True)
    p = pymupdf.open(svg)[0]
    z = 1000 / p.rect.width
    p.get_pixmap(matrix=pymupdf.Matrix(z, z)).save(os.path.join(OUT, "layer_%s.png" % name))

def schematic():
    d = pymupdf.open(os.path.join(PRJ, "build", "schematic.pdf"))
    names = ["top", "usb_input", "charger", "battery", "boost_efuse", "supervisor", "header"]
    assert len(d) == len(names)
    for p, n in zip(d, names):
        if n != "top":
            p.get_pixmap(matrix=pymupdf.Matrix(2, 2)).save(os.path.join(OUT, "sch_%s.png" % n))

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    tmp = tempfile.mkdtemp()
    try:
        b = render_board(tmp)
        iso = ["--perspective", "--zoom", "0.8"]
        jobs = [(b, "board_top", ["--side", "top", "--zoom", "1.2"]), (b, "board_bottom", ["--side", "bottom", "--zoom", "1.2"]),
                (b, "board_iso_top", ["--side", "top", "--rotate", "'-40,0,25'", *iso]),
                (b, "board_iso_bottom", ["--side", "bottom", "--rotate", "'-40,0,-25'", *iso])]
        with ThreadPoolExecutor(4) as e:
            list(e.map(render, jobs))
            list(e.map(layer, [(tmp, "1_front", "F.Cu"), (tmp, "2_gnd", "In1.Cu"), (tmp, "3_inner", "In2.Cu"), (tmp, "4_back", "B.Cu")]))
        schematic()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("ok ->", OUT)
