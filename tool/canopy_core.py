"""Canopy layout engine: config -> layers -> equal panels -> keys -> aligned holes -> ribs.
All dimensions mm. x = length, z = width (plan), y = up. Plan origin at canopy centre.
Outline may be a rectangle (length x width) or a custom polygon (list of (x,z) mm, from DXF).
"""
import math, json, copy

DEFAULTS = {
    "name": "CANOPY", "project": "", "model": "", "length": 6400.0, "width": 1524.0, "height": 152.4, "y_base": 0.0,
    "outline": None,           # custom polygon [[x,z],...] centred; overrides length/width bbox
    "holes_in_outline": [],    # [[x,z,dia],...] extra holes taken from DXF circles
    "materials": {
        "ply":   {"name": "Plywood",         "kind": "wood",    "max": [2400, 1200], "color": "#d2a679", "density": 680},
        "alu":   {"name": "Aluminium sheet", "kind": "metal",   "max": [2000, 600],  "color": "#b8bcc2", "density": 2700},
        "ss304": {"name": "Stainless steel 304", "kind": "metal", "max": [3000, 1500], "color": "#aeb4b9", "density": 7930},
        "steel": {"name": "Mild steel",      "kind": "metal",   "max": [3000, 1500], "color": "#6f7479", "density": 7850},
        "galv":  {"name": "Galvanised steel", "kind": "metal",  "max": [3000, 1250], "color": "#a7adb2", "density": 7850},
        "brass": {"name": "Brass",           "kind": "metal",   "max": [2000, 1000], "color": "#c9a24a", "density": 8500},
        "copper":{"name": "Copper",          "kind": "metal",   "max": [2000, 1000], "color": "#b87333", "density": 8960},
        "dibond":{"name": "Dibond",          "kind": "plastic", "max": [3050, 1500], "color": "#c8c8c8", "density": 1500},
        "acrylic":{"name": "Acrylic",        "kind": "plastic", "max": [3000, 2000], "color": "#a9d6ff", "density": 1190},
    },
    "layers": [],
    "keys": {"w": 100.0, "l": 25.0, "clear": 0.5, "pitch": 900.0},
    "bolts": {"enabled": True, "mode": "seam", "dia": 10.5, "offset": 60.0, "pitch": 600.0, "min_edge": 40.0, "cbore_dia": 22.0, "cbore_depth": 10.0,
              "grid_x": 600.0, "grid_z": 400.0, "grid_ox": 0.0, "grid_oz": 0.0, "add": [], "remove": []},
    "cut_lines": {"x": [], "z": []},   # optional user section lines (override equal division for ALL layers if given)
}

def load_config(path_or_dict):
    c = copy.deepcopy(DEFAULTS)
    d = path_or_dict if isinstance(path_or_dict, dict) else json.load(open(path_or_dict))
    for k, v in d.items():
        if isinstance(v, dict) and isinstance(c.get(k), dict):
            c[k].update(v)
        else:
            c[k] = v
    return c

# ---------------------------------------------------------------- geometry helpers
def poly_bbox(poly):
    xs = [p[0] for p in poly]; zs = [p[1] for p in poly]
    return min(xs), max(xs), min(zs), max(zs)

def clip_poly_rect(poly, x0, x1, z0, z1):
    """Sutherland-Hodgman clip of polygon to rectangle (works for convex clip window, any subject)."""
    def clip(pts, inside, inter):
        out = []
        for i in range(len(pts)):
            a, b = pts[i - 1], pts[i]
            ia, ib = inside(a), inside(b)
            if ia and ib: out.append(b)
            elif ia and not ib: out.append(inter(a, b))
            elif not ia and ib: out.append(inter(a, b)); out.append(b)
        return out
    def ix(xv):  return lambda a, b: (xv, a[1] + (b[1] - a[1]) * (xv - a[0]) / (b[0] - a[0]))
    def iz(zv):  return lambda a, b: (a[0] + (b[0] - a[0]) * (zv - a[1]) / (b[1] - a[1]), zv)
    pts = [tuple(p) for p in poly]
    for ins, it in ((lambda p: p[0] >= x0, ix(x0)), (lambda p: p[0] <= x1, ix(x1)),
                    (lambda p: p[1] >= z0, iz(z0)), (lambda p: p[1] <= z1, iz(z1))):
        if not pts: break
        pts = clip(pts, ins, it)
    return pts

def poly_area(p):
    return 0.5 * sum(p[i - 1][0] * p[i][1] - p[i][0] * p[i - 1][1] for i in range(len(p)))

def point_in_poly(pt, poly):
    x, z = pt; inside = False
    for i in range(len(poly)):
        a, b = poly[i - 1], poly[i]
        if (a[1] > z) != (b[1] > z) and x < (b[0] - a[0]) * (z - a[1]) / (b[1] - a[1]) + a[0]:
            inside = not inside
    return inside

def dist_to_poly_edge(pt, poly):
    best = 1e18
    for i in range(len(poly)):
        a, b = poly[i - 1], poly[i]
        dx, dz = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dz * dz
        t = 0 if L2 == 0 else max(0, min(1, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dz) / L2))
        best = min(best, math.hypot(pt[0] - a[0] - t * dx, pt[1] - a[1] - t * dz))
    return best

# ---------------------------------------------------------------- layout
def n_for(total, mx, allow=0.0):
    n = max(1, math.ceil(total / mx))
    while total / n + allow > mx + 1e-6:
        n += 1
    return n

def seam_positions(lo, hi, n, offset=0.0, min_end=100.0):
    c = (hi - lo) / n
    out = []
    for k in range(0, n + 1):
        p = lo + offset + c * k
        if p - lo > min_end and hi - p > min_end:
            out.append(round(p, 3))
    return out

class Layer:
    pass

def build(cfg):
    cfg = load_config(cfg) if not (isinstance(cfg, dict) and "materials" in cfg and "keys" in cfg and "bolts" in cfg and "layers" in cfg and "length" in cfg) else cfg
    warns = []
    if cfg["outline"]:
        outline = [tuple(p) for p in cfg["outline"]]
        bx0, bx1, bz0, bz1 = poly_bbox(outline)
    else:
        L, W = cfg["length"], cfg["width"]
        outline = [(-L / 2, -W / 2), (L / 2, -W / 2), (L / 2, W / 2), (-L / 2, W / 2)]
        bx0, bx1, bz0, bz1 = -L / 2, L / 2, -W / 2, W / 2
    is_rect = not cfg["outline"]
    obx0, obx1, obz0, obz1 = bx0, bx1, bz0, bz1          # outer envelope (side walls, overall size)
    side_t = max([float(l["thickness"]) for l in cfg["layers"] if l.get("type", "sheet") == "sides" and l.get("thickness") != "fill"] or [0.0])
    if is_rect and side_t > 0:                            # inner layers shrink to fit inside the side walls
        bx0 += side_t; bx1 -= side_t; bz0 += side_t; bz1 -= side_t
        outline = [(bx0, bz0), (bx1, bz0), (bx1, bz1), (bx0, bz1)]
    LL, WW = bx1 - bx0, bz1 - bz0
    OLL, OWW = obx1 - obx0, obz1 - obz0

    # thickness fill
    stack = [l for l in cfg["layers"] if l.get("type", "sheet") != "sides"]
    fixed = sum(l["thickness"] for l in stack if l.get("thickness", "fill") != "fill")
    nfill = sum(1 for l in stack if l.get("thickness", "fill") == "fill")
    for l in cfg["layers"]:
        if l.get("thickness", "fill") == "fill":
            l["_t"] = (cfg["height"] - fixed) / max(nfill, 1)
        else:
            l["_t"] = float(l["thickness"])
    total_t = sum(l["_t"] for l in stack)
    if abs(total_t - cfg["height"]) > 0.05:
        warns.append(f"Layer stack {total_t:.2f} mm differs from canopy height {cfg['height']:.2f} mm")

    keyw, keyl, kcl, kpitch = (cfg["keys"][k] for k in ("w", "l", "clear", "pitch"))
    layers = []
    y = cfg["y_base"]
    for li, ld in enumerate(cfg["layers"]):
        L_ = Layer(); L_.cfg = ld; L_.index = li; L_.name = ld["name"]; L_.type = ld.get("type", "sheet")
        L_.mat = cfg["materials"][ld["material"]]; L_.mat_id = ld["material"]
        L_.t = ld["_t"]; L_.y0 = y; L_.y1 = y + L_.t
        if L_.type == "sides":
            L_.y0 = cfg["y_base"]; L_.y1 = cfg["y_base"] + float(ld.get("height") or cfg["height"])
        else:
            y += L_.t
        L_.code = ld.get("code") or f"L{li + 1}"
        L_.keys_on = bool(ld.get("keys", False)) and L_.type == "sheet"
        L_.holes_on = ld.get("holes", L_.type == "sheet")
        L_.skirt = float(ld.get("skirt", 0)); L_.flange = float(ld.get("flange", 0)); L_.gap = float(ld.get("gap", 0.0))
        L_.equal_gap = not (ld.get('stagger_x') or ld.get('stagger_z') or (cfg.get('cut_lines') or {}).get('x') or (cfg.get('cut_lines') or {}).get('z'))
        L_.panels = []; L_.xs = []; L_.zs = []; L_.members = []
        layers.append(L_)

    # per-layer plan extents: a folded skirt (metal sheet wrapping the edge) pushes the other layers inwards by its thickness
    sk_layers = [l for l in layers if l.type == "sheet" and l.skirt]
    for L_ in layers:
        ins_ = 0.0
        if is_rect and sk_layers and not L_.skirt and L_.type in ("sheet", "ribs", "tube"):
            for s_ in sk_layers:
                if L_.y0 < s_.y0 + s_.skirt - 1e-6:                      # layer shares height with the skirt wall
                    ins_ = max(ins_, s_.t)
                    if s_.flange and L_.y1 > s_.y0 + s_.skirt - s_.t + 1e-6:   # ...and with the inward flange: clear it too
                        ins_ = max(ins_, s_.flange + 0.5)
        L_.bb = (bx0 + ins_, bx1 - ins_, bz0 + ins_, bz1 - ins_)

    # ----- seam grids
    for L_ in layers:
        if L_.type != "sheet":
            continue
        lx0, lx1, lz0, lz1 = L_.bb; lLL, lWW = lx1 - lx0, lz1 - lz0
        ma, mb = L_.mat["max"]
        ori = L_.cfg.get("orient", "auto")
        longx = (lLL >= lWW) if ori == "auto" else (ori == "long-x")
        mx, mz = (ma, mb) if longx else (mb, ma)
        allow_x = (L_.skirt + L_.flange) if L_.skirt else 0.0
        tab = keyl if L_.keys_on else 0.0
        cl = cfg.get("cut_lines") or {}
        offx = float(L_.cfg.get("stagger_x", 0)); offz = float(L_.cfg.get("stagger_z", 0))
        if cl.get("x") or cl.get("z"):
            L_.sx = sorted(cl.get("x", [])); L_.sz = sorted(cl.get("z", []))
        else:
            nx = n_for(lLL, mx - tab, allow_x); nz = n_for(lWW, mz - tab, allow_x)
            L_.sx = seam_positions(lx0, lx1, nx, offx); L_.sz = seam_positions(lz0, lz1, nz, offz)
            if not L_.sx and nx > 1: L_.sx = seam_positions(lx0, lx1, nx, 0)
        L_.xs = [lx0] + L_.sx + [lx1]; L_.zs = [lz0] + L_.sz + [lz1]

    # ----- panels
    for L_ in layers:
        if L_.type != "sheet":
            continue
        lx0, lx1, lz0, lz1 = L_.bb; lLL, lWW = lx1 - lx0, lz1 - lz0
        pid = 0
        for ix in range(len(L_.xs) - 1):
            for iz in range(len(L_.zs) - 1):
                if L_.gap and L_.equal_gap:
                    nxx, nzz = len(L_.xs) - 1, len(L_.zs) - 1
                    px = (lLL - (nxx - 1) * L_.gap) / nxx; pz = (lWW - (nzz - 1) * L_.gap) / nzz
                    x0 = lx0 + ix * (px + L_.gap); x1 = x0 + px; z0 = lz0 + iz * (pz + L_.gap); z1 = z0 + pz
                else:
                    x0 = L_.xs[ix] + (L_.gap / 2 if ix > 0 else 0); x1 = L_.xs[ix + 1] - (L_.gap / 2 if ix < len(L_.xs) - 2 else 0)
                    z0 = L_.zs[iz] + (L_.gap / 2 if iz > 0 else 0); z1 = L_.zs[iz + 1] - (L_.gap / 2 if iz < len(L_.zs) - 2 else 0)
                if is_rect:
                    shape = [(x0, z0), (x1, z0), (x1, z1), (x0, z1)]
                else:
                    shape = clip_poly_rect(outline, x0, x1, z0, z1)
                    if len(shape) < 3 or abs(poly_area(shape)) < 1.0:
                        continue
                pid += 1
                p = {"layer": L_, "ix": ix, "iz": iz, "id": f"{L_.code}-{pid:02d}", "rect": (x0, x1, z0, z1), "shape": shape,
                     "adds": [], "cuts": [], "holes": [], "edges": set()}
                if x0 <= lx0 + 1e-6: p["edges"].add("xmin")
                if x1 >= lx1 - 1e-6: p["edges"].add("xmax")
                if z0 <= lz0 + 1e-6: p["edges"].add("zmin")
                if z1 >= lz1 - 1e-6: p["edges"].add("zmax")
                L_.panels.append(p)
        # keys
        if L_.keys_on:
            lookup = {(p["ix"], p["iz"]): p for p in L_.panels}
            def seg_keys(a, b):  # positions along a segment [a,b]
                ln = b - a
                if ln < 2 * keyw + 40: return []
                nk = max(1, round(ln / kpitch))
                return [a + ln * (k + 0.5) / nk for k in range(nk)]
            for (ix, iz), pa in lookup.items():
                pb = lookup.get((ix + 1, iz))      # neighbour across x seam
                if pb:
                    sx = L_.xs[ix + 1]; za, zb = max(pa["rect"][2], pb["rect"][2]), min(pa["rect"][3], pb["rect"][3])
                    for zc in seg_keys(za, zb):
                        own, oth = (pa, pb) if (ix + iz) % 2 == 0 else (pb, pa)
                        d = 1 if own is pa else -1
                        tab = (sx - (0 if d > 0 else keyl) , sx + (keyl if d > 0 else 0), zc - keyw / 2, zc + keyw / 2)
                        own["adds"].append(tab)
                        oth["cuts"].append(((sx - kcl if d > 0 else sx - keyl - kcl),
                                            (sx + keyl + kcl if d > 0 else sx + kcl), zc - keyw / 2 - kcl, zc + keyw / 2 + kcl))
                pb = lookup.get((ix, iz + 1))      # neighbour across z seam
                if pb:
                    sz = L_.zs[iz + 1]; xa, xb = max(pa["rect"][0], pb["rect"][0]), min(pa["rect"][1], pb["rect"][1])
                    for xc in seg_keys(xa, xb):
                        own, oth = (pa, pb) if (ix + iz) % 2 == 0 else (pb, pa)
                        d = 1 if own is pa else -1
                        tab = (xc - keyw / 2, xc + keyw / 2, sz - (0 if d > 0 else keyl), sz + (keyl if d > 0 else 0))
                        own["adds"].append(tab)
                        oth["cuts"].append((xc - keyw / 2 - kcl, xc + keyw / 2 + kcl,
                                            (sz - kcl if d > 0 else sz - keyl - kcl), (sz + keyl + kcl if d > 0 else sz + kcl)))
            # panel bbox incl tabs -> size check
        for p in L_.panels:
            x0, x1, z0, z1 = p["rect"]
            ex = [a for t in p["adds"] for a in ((t[0], t[2]), (t[1], t[3]))]
            xs_ = [x0, x1] + [e[0] for e in ex]; zs_ = [z0, z1] + [e[1] for e in ex]
            p["bbox"] = (min(xs_), max(xs_), min(zs_), max(zs_))
            sx_, sz_ = p["bbox"][1] - p["bbox"][0], p["bbox"][3] - p["bbox"][2]
            skx = (L_.skirt + L_.flange) * (("xmin" in p["edges"]) + ("xmax" in p["edges"])) if L_.skirt else 0
            skz = (L_.skirt + L_.flange) * (("zmin" in p["edges"]) + ("zmax" in p["edges"])) if L_.skirt else 0
            p["flat"] = (sx_ + skx, sz_ + skz)
            ma, mb = L_.mat["max"]
            ok = (max(p["flat"]) <= max(ma, mb) + 1e-6 and min(p["flat"]) <= min(ma, mb) + 1e-6)
            p["fit"] = ok
            if not ok:
                warns.append(f"{p['id']} flat {p['flat'][0]:.1f} x {p['flat'][1]:.1f} exceeds {L_.mat['name']} max {ma} x {mb}")

    # ----- global aligned holes
    b = cfg["bolts"]; off, pitch, medge = b["offset"], b["pitch"], b["min_edge"]
    sheet_layers = [l for l in layers if l.type == "sheet"]
    allx = sorted({s for l in sheet_layers for s in l.sx}); allz = sorted({s for l in sheet_layers for s in l.sz})
    cand = set()
    def along(lo, hi):
        n = max(1, round((hi - lo - 2 * medge) / pitch))
        return [lo + medge + (hi - lo - 2 * medge) * (k + 0.5) / n for k in range(n)]
    mode = b.get("mode", "seam") if b.get("enabled", True) else "none"
    if mode == "seam":
        for s_ in allx:
            for sg in (-1, 1):
                for zz in along(bz0, bz1):
                    cand.add((round(s_ + sg * off, 1), round(zz, 1)))
        for s_ in allz:
            for sg in (-1, 1):
                for xx in along(bx0, bx1):
                    cand.add((round(xx, 1), round(s_ + sg * off, 1)))
    elif mode == "grid":
        gx, gz = float(b.get("grid_x", 600)), float(b.get("grid_z", 400))
        ox, oz = float(b.get("grid_ox", 0)), float(b.get("grid_oz", 0))
        k = math.floor((bx0 - ox) / gx) - 1
        while ox + k * gx < bx1 + gx:
            m_ = math.floor((bz0 - oz) / gz) - 1
            while oz + m_ * gz < bz1 + gz:
                cand.add((round(ox + k * gx, 1), round(oz + m_ * gz, 1))); m_ += 1
            k += 1
    holes = []
    keyrects = [r for l in sheet_layers for p in l.panels for r in (p["adds"] + p["cuts"])]
    for (hx, hz) in sorted(cand):
        if not point_in_poly((hx, hz), outline) or dist_to_poly_edge((hx, hz), outline) < medge: continue
        if any(abs(hx - s) < medge for s in allx) or any(abs(hz - s) < medge for s in allz): continue
        if any(r[0] - 20 < hx < r[1] + 20 and r[2] - 20 < hz < r[3] + 20 for r in keyrects): continue
        holes.append((hx, hz))
    rem = b.get("remove", [])
    holes = [h for h in holes if not any(abs(h[0] - r[0]) < 6 and abs(h[1] - r[1]) < 6 for r in rem)]
    for hx, hz in b.get("add", []):
        if (hx, hz) not in holes: holes.append((hx, hz))
    if b.get("enabled", True):
        for hx, hz, hd in cfg.get("holes_in_outline", []):
            holes.append((hx, hz))
    holes.sort()
    # assign
    for l in sheet_layers:
        if not l.holes_on: continue
        for p in l.panels:
            for (hx, hz) in holes:
                if point_in_poly((hx, hz), p["shape"]):
                    p["holes"].append((hx, hz))

    # ----- rib layers
    for ri, R in enumerate(layers):
        if R.type not in ("ribs", "tube"):
            continue
        lx0, lx1, lz0, lz1 = R.bb; lLL, lWW = lx1 - lx0, lz1 - lz0
        rt = float(R.cfg.get("tube_w", 40.0)) if R.type == "tube" else float(R.cfg.get("rib_width", 38.1))
        R.tube_t = float(R.cfg.get("tube_t", 2.0))
        below = next((l for l in reversed(layers[:ri]) if l.type == "sheet"), None)
        above = next((l for l in layers[ri + 1:] if l.type == "sheet"), None)
        rx = sorted({s for l in (below, above) if l for s in l.sx}); rz = sorted({s for l in (below, above) if l for s in l.sz})
        tl = cfg.get("tube_lines") or {}
        if R.type == "tube":
            if tl.get("x") or tl.get("z"):
                rx = sorted(tl.get("x", [])); rz = sorted(tl.get("z", []))
            ms = float(R.cfg.get("max_spacing", 0) or 0)
            if ms > 0 and not (tl.get("x") or tl.get("z")):
                def fill_(pos, lo, hi):
                    pts_ = sorted(set([lo + rt / 2] + list(pos) + [hi - rt / 2])); out_ = []
                    for a_, b_ in zip(pts_[:-1], pts_[1:]):
                        n_ = max(1, math.ceil((b_ - a_) / ms)); out_ += [a_ + (b_ - a_) * k / n_ for k in range(n_)]
                    return sorted(set(round(v, 3) for v in out_ + [pts_[-1]]))
                rx = fill_(rx, lx0, lx1); rz = fill_(rz, lz0, lz1)
        if R.cfg.get("perimeter", True) and is_rect and not (tl.get("x") or tl.get("z")):
            rx = sorted(set(rx) | {lx0 + rt / 2, lx1 - rt / 2}); rz = sorted(set(rz) | {lz0 + rt / 2, lz1 - rt / 2})
        mem = []
        for s in rx:
            mem.append({"axis": "z", "pos": s, "a": lz0, "b": lz1})
        xsorted = rx
        for s in rz:
            cuts = [lx0] + [x for x in xsorted] + [lx1]
            for k in range(len(cuts) - 1):
                a = cuts[k] + (rt / 2 if k > 0 else 0); b_ = cuts[k + 1] - (rt / 2 if k < len(cuts) - 2 else 0)
                if b_ - a > 50: mem.append({"axis": "x", "pos": s, "a": a, "b": b_})
        # clip members to outline (custom shapes): sample midpoints
        out = []
        for m in mem:
            if is_rect:
                out.append(m); continue
            n = 80; run = None
            for k in range(n + 1):
                t = m["a"] + (m["b"] - m["a"]) * k / n
                pt = (m["pos"], t) if m["axis"] == "z" else (t, m["pos"])
                ins = point_in_poly(pt, outline)
                if ins and run is None: run = t
                if (not ins or k == n) and run is not None:
                    e = t if ins else m["a"] + (m["b"] - m["a"]) * (k - 1) / n
                    if e - run > 80: out.append({**m, "a": run, "b": e})
                    run = None
        R.members = out; R.rib_w = rt
        for m in R.members:
            ln = m["b"] - m["a"]
            m["len"] = ln
            m["slots"] = []
            if ln > 500 and R.type == "ribs":
                pitch_s = 400.0; n = int((ln - 200) // pitch_s) + 1
                start = m["a"] + (ln - (n - 1) * pitch_s) / 2
                m["slots"] = [start + k * pitch_s for k in range(n)]
        # rib holes pass beside ribs: warn if hole within rib half-width + cbore radius
        for (hx, hz) in (holes if R.type == "ribs" else []):
            for m in R.members:
                d = abs(hx - m["pos"]) if m["axis"] == "z" else abs(hz - m["pos"])
                along_ok = (m["a"] - 1 <= (hz if m["axis"] == "z" else hx) <= m["b"] + 1)
                if along_ok and d < rt / 2 + b["cbore_dia"] / 2 + 2:
                    warns.append(f"Hole ({hx:.0f},{hz:.0f}) too close to rib at {m['pos']:.0f}"); break

    # ----- side walls (separate sheets around the perimeter) + edge trim angle
    for L_ in layers:
        if L_.type != "sides":
            continue
        if not is_rect:
            warns.append(f"{L_.name}: separate side panels are only generated for rectangular outlines"); continue
        t = L_.t; hgt = L_.y1 - L_.y0; fl = float(L_.cfg.get("flange", 0)); L_.flange = fl; L_.h = hgt
        ma, mb = L_.mat["max"]; maxlong, maxshort = max(ma, mb), min(ma, mb)
        if hgt + fl > maxshort + 1e-6: warns.append(f"{L_.name}: height {hgt:.1f} + flange {fl:.1f} exceeds max {maxshort:g}")
        pid = 0; gap = L_.gap
        for edge, (lo, hi) in (("xmin", (obz0, obz1)), ("xmax", (obz0, obz1)), ("zmin", (obx0 + t, obx1 - t)), ("zmax", (obx0 + t, obx1 - t))):
            ln = hi - lo; n = n_for(ln, maxlong, 0)
            pl = (ln - (n - 1) * gap) / n
            for k in range(n):
                a0 = lo + k * (pl + gap); a1 = a0 + pl; pid += 1
                shape = [(0, 0), (pl, 0), (pl, hgt), (0, hgt)]
                p = {"layer": L_, "wall": True, "edge": edge, "id": f"{L_.code}-{pid:02d}", "along": (a0, a1), "ix": 0, "iz": 0,
                     "rect": (0, pl, 0, hgt), "shape": shape, "adds": [], "cuts": [], "holes": [], "edges": set(), "bbox": (0, pl, 0, hgt),
                     "flat": (pl, hgt + fl)}
                ok = max(p["flat"]) <= maxlong + 1e-6 and min(p["flat"]) <= maxshort + 1e-6; p["fit"] = ok
                if not ok: warns.append(f"{p['id']} flat {p['flat'][0]:.1f} x {p['flat'][1]:.1f} exceeds {L_.mat['name']} max {ma} x {mb}")
                L_.panels.append(p)
        leg = float(L_.cfg.get("trim_leg", 0))
        L_.trim = []
        if leg > 0:
            tt = float(L_.cfg.get("trim_t", 1.5)); L_.trim_leg = leg; L_.trim_t = tt
            L_.trim = [{"edge": "xmin", "len": OWW - 2 * t}, {"edge": "xmax", "len": OWW - 2 * t}, {"edge": "zmin", "len": OLL - 2 * t}, {"edge": "zmax", "len": OLL - 2 * t}]

    return {"cfg": cfg, "outline": outline, "bbox": (obx0, obx1, obz0, obz1), "inner_bbox": (bx0, bx1, bz0, bz1), "is_rect": is_rect, "layers": layers, "holes": holes, "warnings": warns}


def unique_parts(layer, tol=0.5):
    """Group identical panels (same shape, tabs, pockets, holes) -> list of (rep, [panels])."""
    groups = []
    for p in layer.panels:
        x0, z0 = p["bbox"][0], p["bbox"][2]
        sig = (tuple(sorted((round(px - x0, 0), round(pz - z0, 0)) for px, pz in p["shape"])),
               tuple(sorted(tuple(round(v - (x0 if i < 2 else z0), 0) for i, v in enumerate(r)) for r in p["adds"])),
               tuple(sorted(tuple(round(v - (x0 if i < 2 else z0), 0) for i, v in enumerate(r)) for r in p["cuts"])),
               tuple(sorted((round(h[0] - x0, 0), round(h[1] - z0, 0)) for h in p["holes"])),
               tuple(sorted(p["edges"])) if layer.skirt else ())
        for g in groups:
            if g[0] == sig:
                g[2].append(p); break
        else:
            groups.append([sig, p, [p]])
    return [(g[1], g[2]) for g in groups]

if __name__ == "__main__":
    import sys
    r = build(sys.argv[1])
    for l in r["layers"]:
        print(l.code, l.name, l.type, "panels", len(l.panels), "members", len(l.members))
    print("holes", len(r["holes"])); print("\n".join(r["warnings"]) or "no warnings")
