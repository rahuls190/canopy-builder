"""Import a custom canopy outline from DXF (or DWG when a converter is installed).
Outline  = largest closed LWPOLYLINE/POLYLINE/SPLINE/ELLIPSE/CIRCLE, or the largest closed chain of LINE/ARC.
Holes    = every CIRCLE that lies inside the outline (diameter taken from the circle).
Sections = optional lines on layers named CUT_X (vertical lines) and CUT_Z (horizontal lines).
Tube frame = optional lines on layers TUBE_X (vertical) and TUBE_Z (horizontal) give tube centre-lines.
"""
import math, os, shutil, subprocess, tempfile
import ezdxf
from ezdxf import path as ezpath

UNIT_MM = {0: 1.0, 1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0, 13: 0.001}

def to_dxf(path):
    if path.lower().endswith(".dxf"):
        return path
    out = tempfile.mkdtemp()
    exe = shutil.which("dwg2dxf")
    if exe:
        dst = os.path.join(out, "conv.dxf"); subprocess.run([exe, "-y", "-o", dst, path], check=True); return dst
    oda = shutil.which("ODAFileConverter") or shutil.which("ODAFileConverter.exe")
    if oda:
        src = os.path.dirname(os.path.abspath(path)); subprocess.run([oda, src, out, "ACAD2018", "DXF", "0", "1", os.path.basename(path)], check=True)
        return os.path.join(out, os.path.splitext(os.path.basename(path))[0] + ".dxf")
    raise RuntimeError("DWG needs a converter (LibreDWG dwg2dxf or ODA File Converter) on this machine. "
                       "Save the drawing as DXF (SAVEAS > AutoCAD DXF) and run again.")

def _area(p): return 0.5 * sum(p[i - 1][0] * p[i][1] - p[i][0] * p[i - 1][1] for i in range(len(p)))

def _simplify(pts, tol=0.05):
    out = []
    for p in pts:
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > tol: out.append(p)
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= tol: out.pop()
    return out

def _chain(segs, tol=0.05):
    """join open entity point-lists into closed loops"""
    segs = [list(s) for s in segs if len(s) > 1]; loops = []
    while segs:
        cur = segs.pop(0)
        grown = True
        while grown:
            grown = False
            if math.hypot(cur[0][0] - cur[-1][0], cur[0][1] - cur[-1][1]) <= tol and len(cur) > 2: break
            for i, s in enumerate(segs):
                for cand in (s, s[::-1]):
                    if math.hypot(cur[-1][0] - cand[0][0], cur[-1][1] - cand[0][1]) <= tol:
                        cur += cand[1:]; segs.pop(i); grown = True; break
                if grown: break
        if len(cur) > 2 and math.hypot(cur[0][0] - cur[-1][0], cur[0][1] - cur[-1][1]) <= tol: loops.append(cur)
    return loops

def load_outline(path, flatten=2.0):
    doc = ezdxf.readfile(to_dxf(path)); msp = doc.modelspace()
    k = UNIT_MM.get(doc.header.get("$INSUNITS", 4), 1.0)
    closed = []; open_segs = []; circles = []; cutx = []; cutz = []; tubex = []; tubez = []
    for e in msp:
        t = e.dxftype(); ly = (e.dxf.layer or "").upper()
        if t == "LINE" and ly in ("CUT_X", "CUT_Z"):
            (cutx if ly == "CUT_X" else cutz).append((e.dxf.start, e.dxf.end)); continue
        if t == "LINE" and ly in ("TUBE_X", "TUBE_Z"):
            (tubex if ly == "TUBE_X" else tubez).append((e.dxf.start, e.dxf.end)); continue
        if t == "CIRCLE":
            circles.append((e.dxf.center.x * k, e.dxf.center.y * k, e.dxf.radius * 2 * k)); continue
        if t in ("LWPOLYLINE", "POLYLINE", "SPLINE", "ELLIPSE", "ARC", "LINE"):
            try:
                pth = ezpath.make_path(e)
                pts = [(v.x * k, v.y * k) for v in pth.flattening(flatten / k)]
            except Exception:
                continue
            isclosed = getattr(e, "is_closed", False) or (t in ("LWPOLYLINE", "POLYLINE") and e.closed)
            if isclosed or (len(pts) > 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 0.05):
                closed.append(_simplify(pts))
            else:
                open_segs.append(pts)
    closed += [_simplify(l) for l in _chain(open_segs)]
    closed = [c for c in closed if len(c) >= 3]
    if not closed: raise RuntimeError("No closed outline found in the DXF (use a closed polyline, or LINE/ARC chain).")
    outline = max(closed, key=lambda c: abs(_area(c)))
    if _area(outline) < 0: outline = outline[::-1]
    xs = [p[0] for p in outline]; zs = [p[1] for p in outline]
    cx, cz = (min(xs) + max(xs)) / 2, (min(zs) + max(zs)) / 2
    outline = [(round(x - cx, 3), round(z - cz, 3)) for x, z in outline]
    from canopy_core import point_in_poly
    holes = [[round(x - cx, 3), round(z - cz, 3), round(d, 3)] for x, z, d in circles if point_in_poly((x - cx, z - cz), outline)]
    cut_lines = {"x": sorted({round(a.x * k - cx, 3) for a, b in cutx}), "z": sorted({round(a.y * k - cz, 3) for a, b in cutz})}
    tube_lines = {"x": sorted({round(a.x * k - cx, 3) for a, b in tubex}), "z": sorted({round(a.y * k - cz, 3) for a, b in tubez})}
    return {"tube_lines": tube_lines, "outline": [list(p) for p in outline], "length": round(max(xs) - min(xs), 3), "width": round(max(zs) - min(zs), 3),
            "holes_in_outline": holes, "cut_lines": cut_lines}

if __name__ == "__main__":
    import sys, json
    r = load_outline(sys.argv[1]); print(len(r["outline"]), r["length"], r["width"], len(r["holes_in_outline"]), r["cut_lines"])
