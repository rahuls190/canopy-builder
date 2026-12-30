import cadquery as cq
from canopy_core import build

def _hex(c):
    c = c.lstrip("#"); return cq.Color(int(c[0:2], 16) / 255, int(c[2:4], 16) / 255, int(c[4:6], 16) / 255)

def _box(x0, x1, y0, y1, z0, z1):
    return cq.Workplane("XY").box(x1 - x0, y1 - y0, z1 - z0, centered=False).translate((x0, y0, z0))

def _cyl(x, z, y0, y1, d):
    return cq.Workplane("XY").add(cq.Solid.makeCylinder(d / 2, y1 - y0, cq.Vector(x, y0, z), cq.Vector(0, 1, 0)))

def _prism(shape, y0, y1):
    pts = [(x, z) for x, z in shape]
    # Workplane "XZ" normal is -Y: build on XZ then flip
    w = cq.Workplane("XZ").polyline(pts).close().extrude(-(y1 - y0)).translate((0, y0, 0))
    return w

def wall_solid(res, p):
    L = p["layer"]; bx0, bx1, bz0, bz1 = res["bbox"]; t = L.t; a0, a1 = p["along"]; fl = L.flange; y0, y1 = L.y0, L.y1
    e = p["edge"]
    if e == "xmin":   s = _box(bx0, bx0 + t, y0, y1, a0, a1); s = s.union(_box(bx0, bx0 + fl, y1 - t, y1, a0, a1)) if fl else s
    elif e == "xmax": s = _box(bx1 - t, bx1, y0, y1, a0, a1); s = s.union(_box(bx1 - fl, bx1, y1 - t, y1, a0, a1)) if fl else s
    elif e == "zmin": s = _box(a0, a1, y0, y1, bz0, bz0 + t); s = s.union(_box(a0, a1, y1 - t, y1, bz0, bz0 + fl)) if fl else s
    else:             s = _box(a0, a1, y0, y1, bz1 - t, bz1); s = s.union(_box(a0, a1, y1 - t, y1, bz1 - fl, bz1)) if fl else s
    return s

def trim_solid(res, L, tr, y_floor):
    bx0, bx1, bz0, bz1 = res["bbox"]; t = L.t; g = L.trim_leg; tt = L.trim_t; e = tr["edge"]; ln = tr["len"]
    if e in ("xmin", "xmax"):
        sg = 1 if e == "xmin" else -1; xw = bx0 + t if e == "xmin" else bx1 - t
        v = _box(min(xw, xw + sg * tt), max(xw, xw + sg * tt), y_floor, y_floor + g, bz0 + t, bz0 + t + ln)
        h = _box(min(xw, xw + sg * g), max(xw, xw + sg * g), y_floor, y_floor + tt, bz0 + t, bz0 + t + ln)
    else:
        sg = 1 if e == "zmin" else -1; zw = bz0 + t if e == "zmin" else bz1 - t
        v = _box(bx0 + t, bx0 + t + ln, y_floor, y_floor + g, min(zw, zw + sg * tt), max(zw, zw + sg * tt))
        h = _box(bx0 + t, bx0 + t + ln, y_floor, y_floor + tt, min(zw, zw + sg * g), max(zw, zw + sg * g))
    return v.union(h)

def panel_solid(res, p):
    if p.get("wall"): return wall_solid(res, p)
    L = p["layer"]; cfg = res["cfg"]; b = cfg["bolts"]
    solid = _prism(p["shape"], L.y0, L.y1)
    for r in p["adds"]:
        solid = solid.union(_box(r[0], r[1], L.y0, L.y1, r[2], r[3]))
    for r in p["cuts"]:
        solid = solid.cut(_box(r[0], r[1], L.y0 - 1, L.y1 + 1, r[2], r[3]))
    for (hx, hz) in p["holes"]:
        solid = solid.cut(_cyl(hx, hz, L.y0 - 1, L.y1 + 1, b["dia"]))
        cb = L.cfg.get("cbore")
        if cb in ("top", "bottom"):
            d, h = b["cbore_dia"], min(b["cbore_depth"], L.t * 0.6)
            solid = solid.cut(_cyl(hx, hz, L.y1 - h if cb == "top" else L.y0 - 1, L.y1 + 1 if cb == "top" else L.y0 + h, d))
    if L.skirt:
        t = L.t; sk = L.skirt; fl = L.flange; x0, x1, z0, z1 = p["rect"]; bx0, bx1, bz0, bz1 = res["inner_bbox"]
        if "xmin" in p["edges"]:
            solid = solid.union(_box(bx0, bx0 + t, L.y0, L.y0 + sk, z0, z1))
            if fl: solid = solid.union(_box(bx0, bx0 + fl, L.y0 + sk - t, L.y0 + sk, z0, z1))
        if "xmax" in p["edges"]:
            solid = solid.union(_box(bx1 - t, bx1, L.y0, L.y0 + sk, z0, z1))
            if fl: solid = solid.union(_box(bx1 - fl, bx1, L.y0 + sk - t, L.y0 + sk, z0, z1))
        if "zmin" in p["edges"]:
            solid = solid.union(_box(x0, x1, L.y0, L.y0 + sk, bz0, bz0 + t))
            if fl: solid = solid.union(_box(x0, x1, L.y0 + sk - t, L.y0 + sk, bz0, bz0 + fl))
        if "zmax" in p["edges"]:
            solid = solid.union(_box(x0, x1, L.y0, L.y0 + sk, bz1 - t, bz1))
            if fl: solid = solid.union(_box(x0, x1, L.y0 + sk - t, L.y0 + sk, bz1 - fl, bz1))
    return solid

def tube_solid(R, m):
    w = R.rib_w; tt = R.tube_t
    if m["axis"] == "z":
        s = _box(m["pos"] - w / 2, m["pos"] + w / 2, R.y0, R.y1, m["a"], m["b"])
        s = s.cut(_box(m["pos"] - w / 2 + tt, m["pos"] + w / 2 - tt, R.y0 + tt, R.y1 - tt, m["a"] - 1, m["b"] + 1))
    else:
        s = _box(m["a"], m["b"], R.y0, R.y1, m["pos"] - w / 2, m["pos"] + w / 2)
        s = s.cut(_box(m["a"] - 1, m["b"] + 1, R.y0 + tt, R.y1 - tt, m["pos"] - w / 2 + tt, m["pos"] + w / 2 - tt))
    return s

def rib_solid(R, m):
    if R.type == "tube": return tube_solid(R, m)
    rt = R.rib_w
    if m["axis"] == "z":
        s = _box(m["pos"] - rt / 2, m["pos"] + rt / 2, R.y0, R.y1, m["a"], m["b"])
        for c in m["slots"]:
            sl = cq.Workplane("XY").box(250, R.t * 0.5, rt + 2, centered=True).translate((0, 0, 0))  # slot along z
            sl = cq.Workplane("XY").box(rt + 2, R.t * 0.5, 250).edges("|X").fillet(min(R.t * 0.2, 20)).translate((m["pos"], (R.y0 + R.y1) / 2, c))
            s = s.cut(sl)
    else:
        s = _box(m["a"], m["b"], R.y0, R.y1, m["pos"] - rt / 2, m["pos"] + rt / 2)
        for c in m["slots"]:
            sl = cq.Workplane("XY").box(250, R.t * 0.5, rt + 2).edges("|Z").fillet(min(R.t * 0.2, 20)).translate((c, (R.y0 + R.y1) / 2, m["pos"]))
            s = s.cut(sl)
    return s

def export_step(res, path):
    cfg = res["cfg"]; asm = cq.Assembly(name=cfg["name"].replace(" ", "_"))
    n = 0
    for L in res["layers"]:
        grp = f"{L.code} {L.name.upper()} ({L.mat['name']} {L.t:g})"
        col = _hex(L.mat["color"])
        if L.type in ("sheet", "sides"):
            for p in L.panels:
                asm.add(panel_solid(res, p), name=f"{p['id']}  {L.name}", color=col); n += 1
            if L.type == "sides" and getattr(L, "trim", None):
                first = next(l for l in res["layers"] if l.type == "sheet")
                for i, tr in enumerate(L.trim, 1):
                    asm.add(trim_solid(res, L, tr, first.y1), name=f"{L.code}-TRIM-{i:02d} edge trim angle", color=col); n += 1
        else:
            for i, m in enumerate(L.members, 1):
                asm.add(rib_solid(L, m), name=f"{L.code}-{i:02d}  {L.name} rib", color=col); n += 1
    # rods
    b = cfg["bolts"]; stack = [l for l in res["layers"] if l.type != "sides"]; y0 = stack[0].y0; y1 = stack[-1].y1
    rod = _hex("#7c8085")
    for k, (hx, hz) in enumerate(res["holes"], 1):
        asm.add(_cyl(hx, hz, y0 + 3, y1 - 3, 10.0), name=f"ROD {k:02d}", color=rod); n += 1
    asm.export(path)
    return n

if __name__ == "__main__":
    import sys
    r = build(sys.argv[1]); print("parts", export_step(r, sys.argv[2]))
