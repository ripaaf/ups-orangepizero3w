"""shot.py layer x0 y0 x1 y1 out.png -- crop of one copper layer (board mm)"""
import sys, subprocess, pymupdf
CLI = r"C:/Program Files/KiCad/9.0/bin/kicad-cli.exe"
lay, x0, y0, x1, y1, out = sys.argv[1], *map(float, sys.argv[2:6]), sys.argv[6]
subprocess.run([CLI, "pcb", "export", "svg", "--layers", lay + ",Edge.Cuts", "--mode-single", "--page-size-mode", "2", "--exclude-drawing-sheet", "-o", "build/shot.svg", "OPI3W_UPS_RevB.kicad_pcb"], capture_output=True)
p = pymupdf.open("build/shot.svg")[0]; r = p.rect; s = r.width / 65.1
c = pymupdf.Rect(x0 * s, y0 * s, x1 * s, y1 * s); z = 1500 / c.width
p.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=c).save(out)
