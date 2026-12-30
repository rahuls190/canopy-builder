"""A3 landscape sheets on the Viso title-block template: assembly sheet, layer plans, per-part production drawings."""
import io, math, datetime, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon, Circle, Rectangle
import pypdf
from pypdf import PdfReader, PdfWriter, PageObject, Transformation
from reportlab.pdfgen import canvas
from canopy_core import build, unique_parts, point_in_poly

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "template.pdf")
A3W, A3H = 1190.55, 841.89
S = A3H / 612.0
TX = A3W - 792 * S
AX0, AY0, AW, AH = 24.0, 24.0, 1000.0, 700.0       # drawing area on page (pt)
STD = [1, 2, 5, 10, 15, 20, 25, 30, 40, 50, 75, 100, 150, 200, 250, 500]
DENS = {"ply": 680, "alu": 2700, "dibond": 1500, "acrylic": 1190}
ORANGE = "#f7941d"

def pick_scale(wmm, hmm, wpt, hpt):
    for n in STD:
        k = 2.83465 / n
        if wmm * k <= wpt and hmm * k <= hpt:
            return n
    return STD[-1]

def fig_area():
    fig = plt.figure(figsize=(AW / 72, AH / 72))
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, AW); ax.set_ylim(0, AH); ax.axis("off")
    return fig, ax

def txt(ax, x, y, s, size=7, ha="left", va="center", **kw):
    ax.text(x, y, s, fontsize=size, ha=ha, va=va, **kw)

def dim_h(ax, x0, x1, y, label, size=6.5, ext=None):
    ax.annotate("", xy=(x0, y), xytext=(x1, y), arrowprops=dict(arrowstyle="<->", lw=0.5, color="k", shrinkA=0, shrinkB=0))
    txt(ax, (x0 + x1) / 2, y + 5, label, size, ha="center")
    if ext is not None:
        for xx in (x0, x1): ax.plot([xx, xx], [ext, y + 2], lw=0.3, color="k")

def dim_v(ax, y0, y1, x, label, size=6.5, ext=None):
    ax.annotate("", xy=(x, y0), xytext=(x, y1), arrowprops=dict(arrowstyle="<->", lw=0.5, color="k", shrinkA=0, shrinkB=0))
    txt(ax, x + 4, (y0 + y1) / 2, label, size, ha="left", rotation=90, va="center")
    if ext is not None:
        for yy in (y0, y1): ax.plot([ext, x + 2], [yy, yy], lw=0.3, color="k")

def table(ax, x, y, cols, rows, widths, size=6, rh=11, title=None, hdr_fill="#eeeeee"):
    if title: txt(ax, x + sum(widths) / 2, y + 8, title, size + 1, ha="center", weight="bold")
    cy = y - rh
    ax.add_patch(Rectangle((x, y - rh), sum(widths), rh, fc=hdr_fill, ec="k", lw=0.5))
    cx = x
    for c, w in zip(cols, widths):
        txt(ax, cx + w / 2, y - rh / 2, c, size, ha="center"); cx += w
    for r in rows:
        y -= rh
        ax.add_patch(Rectangle((x, y - rh), sum(widths), rh, fc="w", ec="k", lw=0.4))
        cx = x
        for v, w in zip(r, widths):
            txt(ax, cx + w / 2, y - rh / 2, str(v), size, ha="center"); cx += w
    return y - rh

# ------------------------------------------------------------------ data
def part_rows(res):
    """Numbered unique parts across all layers (items) with qty."""
    items = []; n = 0
    for L in res["layers"]:
        if L.type in ("sheet", "sides"):
            for rep, plist in unique_parts(L):
                n += 1
                items.append({"item": n, "layer": L, "rep": rep, "plist": plist, "qty": len(plist), "kind": "sheet",
                              "pn": f"{res['cfg']['model'] or res['cfg']['name']} - {plist[0]['id']}" + (f"..{plist[-1]['id'][-2:]}" if len(plist) > 1 else ""),
                              "size": rep["bbox"], "flat": rep["flat"]})
            if L.type == "sides" and getattr(L, "trim", None):
                gs = {}
                for tr in L.trim: gs.setdefault(round(tr["len"]), []).append(tr)
                for ln, trs in sorted(gs.items()):
                    n += 1
                    items.append({"item": n, "layer": L, "rep": trs[0], "plist": trs, "qty": len(trs), "kind": "trim",
                                  "pn": f"{res['cfg']['model'] or res['cfg']['name']} - {L.code}-TRIM{ln}", "size": (0, ln, 0, L.trim_leg), "flat": (ln, 2 * L.trim_leg)})
        else:
            groups = {}
            for m in L.members:
                groups.setdefault((m["axis"], round(m["len"], 0)), []).append(m)
            for (ax_, ln), ms in sorted(groups.items()):
                n += 1
                items.append({"item": n, "layer": L, "rep": ms[0], "plist": ms, "qty": len(ms), "kind": "rib",
                              "pn": f"{res['cfg']['model'] or res['cfg']['name']} - {L.code}-{ax_.upper()}{int(ln)}",
                              "size": (0, ln, 0, L.rib_w), "flat": (ln, L.t)})
    return items

def weight_kg(res):
    w = 0.0
    for L in res["layers"]:
        d = L.mat.get("density") or DENS.get(L.mat_id, 700)
        if L.type in ("sheet", "sides"):
            from canopy_core import poly_area
            w += sum(abs(poly_area(p["shape"])) for p in L.panels) * L.t * 1e-9 * d
        elif L.type == "tube":
            ar = L.rib_w * L.t - (L.rib_w - 2 * L.tube_t) * (L.t - 2 * L.tube_t)
            w += sum(m["len"] * ar for m in L.members) * 1e-9 * d
        else:
            w += sum(m["len"] * L.rib_w * L.t for m in L.members) * 1e-9 * d
    return w * 1.0

# ------------------------------------------------------------------ iso
C30, S30 = math.cos(math.radians(30)), math.sin(math.radians(30))
def iso(x, y, z): return ((x - z) * C30, y - (x + z) * S30)

def draw_extrusion(ax, shape, y0, y1, color, k, ec="#444"):
    pts = list(shape); n = len(pts)
    # orientation: make CCW in (x,z)
    area = sum(pts[i - 1][0] * pts[i][1] - pts[i][0] * pts[i - 1][1] for i in range(n))
    if area < 0: pts = pts[::-1]
    for i in range(n):
        a, b = pts[i - 1], pts[i]
        nx, nz = (b[1] - a[1]), -(b[0] - a[0])      # outward normal for CCW (x,z)
        if nx * 1 + nz * 1 > 0:                      # facing viewer (+x,+z)
            q = [iso(a[0], y0, a[1]), iso(b[0], y0, b[1]), iso(b[0], y1, b[1]), iso(a[0], y1, a[1])]
            ax.add_patch(Polygon([(p[0] * k, p[1] * k) for p in q], fc=color, ec=ec, lw=0.25, alpha=0.9))
    top = [iso(p[0], y1, p[1]) for p in pts]
    ax.add_patch(Polygon([(p[0] * k, p[1] * k) for p in top], fc=color, ec=ec, lw=0.3, alpha=0.95))

# ------------------------------------------------------------------ sheets
def assembly_sheet(res):
    cfg = res["cfg"]; fig, ax = fig_area()
    bx0, bx1, bz0, bz1 = res["bbox"]; LL, WW = bx1 - bx0, bz1 - bz0
    items = part_rows(res)
    # --- bottom view
    PW, PH = 620.0, 300.0
    N = pick_scale(LL + 600, WW + 400, PW, PH); k = 2.83465 / N
    ox = 50 + (PW - LL * k) / 2; oy = 330 + (PH - WW * k) / 2
    def P(x, z): return (ox + (x - bx0) * k, oy + (bz1 - z) * k)          # view from below: z flipped
    bl = next(l for l in res["layers"] if l.type == "sheet")
    for p in bl.panels:
        ax.add_patch(Polygon([P(*q) for q in p["shape"]], fc="#fbf3e6", ec="k", lw=0.8))
    for (hx, hz) in res["holes"]:
        cx, cy = P(hx, hz); ax.add_patch(Circle((cx, cy), max(res["cfg"]["bolts"]["dia"] * k / 2, 0.9), fc="w", ec="k", lw=0.4))
    for it in items:
        if it["layer"] is bl and it["kind"] == "sheet":
            for p in it["plist"]:
                x0, x1, z0, z1 = p["bbox"]; cx, cy = P((x0 + x1) / 2, (z0 + z1) / 2)
                ax.add_patch(Circle((cx, cy), 6.5, fc="w", ec="k", lw=0.6)); txt(ax, cx, cy, str(it["item"]), 6, ha="center")
    txt(ax, ox + LL * k / 2, oy - 22, "BOTTOM VIEW", 8, ha="center", weight="bold")
    xs = bl.xs; zs = bl.zs
    for a, b in zip(xs[:-1], xs[1:]):
        dim_h(ax, P(a, 0)[0], P(b, 0)[0], oy + WW * k + 14, f"{b - a:.0f}", ext=oy + WW * k + 2)
    dim_h(ax, P(bx0, 0)[0], P(bx1, 0)[0], oy + WW * k + 34, f"{LL:.0f}", size=7.5, ext=oy + WW * k + 2)
    for a, b in zip(zs[:-1], zs[1:]):
        dim_v(ax, P(0, a)[1], P(0, b)[1], ox + LL * k + 12, f"{b - a:.0f}", ext=ox + LL * k + 2)
    dim_v(ax, P(0, bz0)[1], P(0, bz1)[1], ox + LL * k + 34, f"{WW:.0f}", size=7.5, ext=ox + LL * k + 2)
    # --- front view
    fy = 290; H = sum(l.t for l in res["layers"] if l.type != "sides")
    yk = k * 1.0
    ax.add_patch(Rectangle((ox, fy - 30), LL * k, 0, fc="none", ec="none"))
    yy = fy - 30
    for L in [l for l in res["layers"] if l.type != "sides"]:
        ax.add_patch(Rectangle((ox, yy), LL * k, max(L.t * k, 0.6), fc=L.mat["color"], ec="k", lw=0.5)); yy += max(L.t * k, 0.6)
    dim_v(ax, fy - 30, yy, ox + LL * k + 12, f"{H:.1f}", ext=ox + LL * k + 2)
    txt(ax, ox + LL * k / 2, fy - 52, "FRONT VIEW", 8, ha="center", weight="bold")
    # --- exploded isometric (right-bottom)
    ex = 790; ey = 200
    allx = [];
    kk = 0.0
    ext_x = LL + WW; kk = min(300 / (ext_x * C30), 130 / ((LL + WW) * S30 + H * 5))
    gap = max(H * 1.5, 0.07 * max(LL, WW))
    pts_all = []
    for i, L in enumerate(res["layers"]):
        yb = i * gap
        pts_all += [iso(bx0, yb, bz0), iso(bx1, yb, bz1), iso(bx0, yb, bz1), iso(bx1, yb, bz0)]
    umin = min(p[0] for p in pts_all); umax = max(p[0] for p in pts_all)
    vmin = min(p[1] for p in pts_all); vmax = max(p[1] for p in pts_all) + H
    kk = min(320 / (umax - umin), 190 / (vmax - vmin))
    gx = 640; gy = 50
    sub = fig.add_axes([0, 0, 1, 1], facecolor="none"); sub.set_xlim(0, AW); sub.set_ylim(0, AH); sub.axis("off")
    for i, L in enumerate(res["layers"]):
        yb = i * gap
        def T(shape): return shape
        col = L.mat["color"]
        class _A:  # translate drawing into place
            pass
        # draw into a temp patch list then translate
        before = len(ax.patches)
        if L.type == "sheet":
            for p in L.panels:
                draw_extrusion(ax, p["shape"], yb, yb + L.t * 3 + 0.5, col, kk)
        elif L.type == "sides":
            t_ = L.t
            for p in L.panels:
                a0, a1 = p["along"]; e = p["edge"]
                rect = {"xmin": [(bx0, a0), (bx0 + t_, a0), (bx0 + t_, a1), (bx0, a1)], "xmax": [(bx1 - t_, a0), (bx1, a0), (bx1, a1), (bx1 - t_, a1)],
                        "zmin": [(a0, bz0), (a1, bz0), (a1, bz0 + t_), (a0, bz0 + t_)], "zmax": [(a0, bz1 - t_), (a1, bz1 - t_), (a1, bz1), (a0, bz1)]}[e]
                draw_extrusion(ax, rect, yb, yb + (L.y1 - L.y0), col, kk)
        else:
            for m in L.members:
                rt = L.rib_w
                rect = [(m["pos"] - rt / 2, m["a"]), (m["pos"] + rt / 2, m["a"]), (m["pos"] + rt / 2, m["b"]), (m["pos"] - rt / 2, m["b"])] if m["axis"] == "z" else \
                       [(m["a"], m["pos"] - rt / 2), (m["b"], m["pos"] - rt / 2), (m["b"], m["pos"] + rt / 2), (m["a"], m["pos"] + rt / 2)]
                draw_extrusion(ax, rect, yb, yb + L.t * 1.2, col, kk)
        for pch in ax.patches[before:]:
            xy = pch.get_xy(); pch.set_xy([(a - umin * kk + gx, b - vmin * kk + gy + 0) for a, b in xy])
        # label
        lx = (iso(bx1, yb, bz0)[0] - umin) * kk + gx + 8; ly = (iso(bx1, yb, bz0)[1] - vmin) * kk + gy
        txt(ax, lx, ly, f"{L.code} {L.name}", 6)
    txt(ax, gx + 160, gy - 22, "EXPLODED ASSEMBLY (NTS)", 7.5, ha="center", weight="bold")
    # --- tables
    rows = []
    for it in items:
        L = it["layer"]; sx = it["size"][1] - it["size"][0]; sz = it["size"][3] - it["size"][2]
        desc = f"{L.name} {max(sx, sz):.0f} x {min(sx, sz):.0f} x {L.t:g}"
        rows.append((it["item"], it["pn"], desc, it["qty"]))
    ty = AH - 22
    # keep table inside area, two columns if needed
    maxrows = 30
    y_end = table(ax, 660, ty, ["ITEM", "PART NUMBER", "DESCRIPTION", "QTY"], rows[:maxrows], [30, 120, 160, 28], rh=9.2, size=5.5, title="SECTIONS & QUANTITIES")
    if len(rows) > maxrows:
        txt(ax, 660, y_end - 8, f"... +{len(rows) - maxrows} more items, see following sheets", 5.5)
    nh = len(res["holes"])
    fx = [("M10 THREADED ROD (TIE)", nh), ("M10 NUT", nh * 2), ("M10 FLAT WASHER", nh * 2)]
    b = cfg["bolts"]
    if nh:
        table(ax, 660, 372, ["DESCRIPTION", "QTY"], [(d, q) for d, q in fx], [220, 40], rh=10.5, size=5.5, title="FIXINGS")
    w = weight_kg(res)
    # notes
    if res["warnings"]:
        for i, wn in enumerate(res["warnings"][:4]):
            txt(ax, 10, 20 - i * 8, "WARNING: " + wn, 5.5, color="#c00000")
    return fig, dict(scale=N, weight=w)

def layers_sheet(res):
    cfg = res["cfg"]; fig, ax = fig_area(); bx0, bx1, bz0, bz1 = res["bbox"]; LL, WW = bx1 - bx0, bz1 - bz0
    layers = res["layers"]; nl = len(layers)
    cols = 2 if nl > 3 else 1
    rows_ = math.ceil(nl / cols)
    cw, ch = (AW - 20) / cols, (AH - 20) / rows_
    N = pick_scale(LL, WW, cw - 50, ch - 60); k = 2.83465 / N
    for i, L in enumerate(layers):
        c, r = i % cols, i // cols
        ox = 15 + c * cw + 20; oy = AH - 14 - r * ch - 40 - WW * k
        mat = L.mat["color"]
        if L.type == "sheet":
            for p in L.panels:
                ax.add_patch(Polygon([(ox + (x - bx0) * k, oy + (z - bz0) * k) for x, z in p["shape"]], fc=mat, ec="k", lw=0.6, alpha=0.55))
                for r_ in p["adds"]: ax.add_patch(Rectangle((ox + (r_[0] - bx0) * k, oy + (r_[2] - bz0) * k), (r_[1] - r_[0]) * k, (r_[3] - r_[2]) * k, fc=mat, ec="k", lw=0.5))
                for r_ in p["cuts"]: ax.add_patch(Rectangle((ox + (r_[0] - bx0) * k, oy + (r_[2] - bz0) * k), (r_[1] - r_[0]) * k, (r_[3] - r_[2]) * k, fc="w", ec="#c00000", lw=0.4, ls="--"))
                x0, x1, z0, z1 = p["bbox"]
                txt(ax, ox + ((x0 + x1) / 2 - bx0) * k, oy + ((z0 + z1) / 2 - bz0) * k + 5, p["id"], 6, ha="center", weight="bold")
                txt(ax, ox + ((x0 + x1) / 2 - bx0) * k, oy + ((z0 + z1) / 2 - bz0) * k - 5, f"{x1 - x0:.0f} x {z1 - z0:.0f}", 5.5, ha="center")
            if L.holes_on:
                for (hx, hz) in res["holes"]:
                    ax.add_patch(Circle((ox + (hx - bx0) * k, oy + (hz - bz0) * k), max(cfg["bolts"]["dia"] * k / 2, 0.8), fc="w", ec="k", lw=0.35))
        elif L.type == "sides":
            t_ = max(L.t, 6 / k)
            for p in L.panels:
                a0, a1 = p["along"]; e = p["edge"]
                r_ = {"xmin": (bx0, a0, t_, a1 - a0), "xmax": (bx1 - t_, a0, t_, a1 - a0), "zmin": (a0, bz0, a1 - a0, t_), "zmax": (a0, bz1 - t_, a1 - a0, t_)}[e]
                ax.add_patch(Rectangle((ox + (r_[0] - bx0) * k, oy + (r_[1] - bz0) * k), r_[2] * k, r_[3] * k, fc=mat, ec="k", lw=0.6))
                cx_ = r_[0] + r_[2] / 2; cz_ = r_[1] + r_[3] / 2
                off_ = {"xmin": (14, 0), "xmax": (-14, 0), "zmin": (0, 8), "zmax": (0, -8)}[e]
                txt(ax, ox + (cx_ - bx0) * k + off_[0], oy + (cz_ - bz0) * k + off_[1], p["id"], 5.5, ha="center")
        else:
            for m in L.members:
                rt = L.rib_w
                if m["axis"] == "z": ax.add_patch(Rectangle((ox + (m["pos"] - rt / 2 - bx0) * k, oy + (m["a"] - bz0) * k), rt * k, (m["b"] - m["a"]) * k, fc=mat, ec="k", lw=0.4))
                else: ax.add_patch(Rectangle((ox + (m["a"] - bx0) * k, oy + (m["pos"] - rt / 2 - bz0) * k), (m["b"] - m["a"]) * k, rt * k, fc=mat, ec="k", lw=0.4))
        txt(ax, ox, oy + WW * k + 12, f"{L.code}  {L.name.upper()} - {L.mat['name']} {L.t:g} mm" + (f"   (plan, 1:{N})"), 7.5, weight="bold")
    return fig, {}

def part_sheet(res, it):
    cfg = res["cfg"]; fig, ax = fig_area(); L = it["layer"]; rep = it["rep"]
    if it["kind"] in ("rib", "trim"):
        m = rep; rt = L.rib_w if it["kind"] == "rib" else L.trim_leg; ln = m["len"]
        shape = [(0, 0), (ln, 0), (ln, rt), (0, rt)]; holes = []; adds = []; cuts = []
        x0 = 0; z0 = 0; w_, h_ = ln, rt; slots = [c - m["a"] for c in m.get("slots", [])]
    else:
        x0, x1, z0, z1 = rep["bbox"]; w_, h_ = x1 - x0, z1 - z0
        shape = [(x - x0, z - z0) for x, z in rep["shape"]]
        holes = [(hx - x0, hz - z0) for hx, hz in rep["holes"]]
        adds = [(a - x0, b - x0, c - z0, d - z0) for a, b, c, d in rep["adds"]]
        cuts = [(a - x0, b - x0, c - z0, d - z0) for a, b, c, d in rep["cuts"]]; slots = []
    PW, PH = 640.0, 430.0
    fs = (L.skirt + L.flange) * 2 if L.skirt else 0
    N = pick_scale(w_ + 260 + fs, h_ + 220 + fs, PW, PH); k = 2.83465 / N
    ox = 80 + (PW - w_ * k) / 2; oy = 190 + (PH - h_ * k) / 2
    def P(x, z): return (ox + x * k, oy + z * k)
    ax.add_patch(Polygon([P(*q) for q in shape], fc="#fbf3e6", ec="k", lw=1.0))
    for r in adds: ax.add_patch(Rectangle(P(r[0], r[2]), (r[1] - r[0]) * k, (r[3] - r[2]) * k, fc="#fbf3e6", ec="k", lw=1.0))
    for r in cuts: ax.add_patch(Rectangle(P(r[0], r[2]), (r[1] - r[0]) * k, (r[3] - r[2]) * k, fc="w", ec="k", lw=1.0))
    for c in slots:
        ax.add_patch(Rectangle(P(c - 125, h_ / 2 - L.t * 0.25 if False else rt * 0.0), 0, 0, fc="none", ec="none"))
    if L.skirt and it["kind"] == "sheet":
        sk = L.skirt + L.flange
        for e, r in (("xmin", (-sk, 0, 0, h_)), ("xmax", (w_, w_ + sk, 0, h_)), ("zmin", (0, w_, -sk, 0)), ("zmax", (0, w_, h_, h_ + sk))):
            if e in rep["edges"]:
                ax.add_patch(Rectangle(P(r[0], r[2]), (r[1] - r[0]) * k, (r[3] - r[2]) * k, fc="#e6e6e6", ec="k", lw=0.6, ls="--"))
                bend = L.skirt
                if e == "xmin": ax.plot([P(-bend, 0)[0]] * 2, [P(0, 0)[1], P(0, h_)[1]], lw=0.5, ls="-.", color="#c00000")
                if e == "xmax": ax.plot([P(w_ + bend, 0)[0]] * 2, [P(0, 0)[1], P(0, h_)[1]], lw=0.5, ls="-.", color="#c00000")
                if e == "zmin": ax.plot([P(0, 0)[0], P(w_, 0)[0]], [P(0, -bend)[1]] * 2, lw=0.5, ls="-.", color="#c00000")
                if e == "zmax": ax.plot([P(0, 0)[0], P(w_, 0)[0]], [P(0, h_ + bend)[1]] * 2, lw=0.5, ls="-.", color="#c00000")
        txt(ax, ox, oy - 40, "Grey = skirt / flange flat pattern; red chain line = 90 deg bend (skirt up, flange inward)", 5.5)
    b = cfg["bolts"]; hrows = []
    for i, (hx, hz) in enumerate(holes, 1):
        cx, cy = P(hx, hz); r = max(b["dia"] * k / 2, 1.2)
        ax.add_patch(Circle((cx, cy), r, fc="w", ec="k", lw=0.6)); ax.plot([cx - r - 3, cx + r + 3], [cy, cy], lw=0.25, color="k"); ax.plot([cx, cx], [cy - r - 3, cy + r + 3], lw=0.25, color="k")
        txt(ax, cx + r + 2, cy + r + 2, f"H{i}", 5.5)
        cb = L.cfg.get("cbore")
        hrows.append((f"H{i}", f"{hx:.1f}", f"{hz:.1f}", f"{b['dia']:g}", f"CB {b['cbore_dia']:g}x{min(b['cbore_depth'], L.t * 0.6):g} {cb}" if cb in ("top", "bottom") else "-"))
    if it["kind"] == "rib":
        for c in slots:
            ax.add_patch(Rectangle(P(c - 125, rt * 0.0), 0, 0, fc="none", ec="none"))
    dim_h(ax, P(0, 0)[0], P(w_, 0)[0], oy + h_ * k + 24, f"{w_:.1f}", size=7.5, ext=oy + h_ * k + 2)
    dim_v(ax, P(0, 0)[1], P(0, h_)[1], ox + w_ * k + 24, f"{h_:.1f}", size=7.5, ext=ox + w_ * k + 2)
    # hole dims from datum (bottom-left) along bottom and left
    xs = sorted({round(h[0], 1) for h in holes})[:14]; zs = sorted({round(h[1], 1) for h in holes})[:10]
    if xs:
        prev = 0
        for xv in xs:
            dim_h(ax, P(prev, 0)[0], P(xv, 0)[0], oy - 18, f"{xv - prev:.0f}", size=5.5, ext=oy - 2); prev = xv
    if zs:
        prev = 0
        for zv in zs:
            dim_v(ax, P(0, prev)[1], P(0, zv)[1], ox - 24, f"{zv - prev:.0f}", size=5.5, ext=ox - 2); prev = zv
    # keys list
    tx = 740
    txt(ax, tx, 700 - 8, f"PART  {it['pn']}", 8, weight="bold")
    info = [("LAYER", f"{L.code} {L.name}"), ("MATERIAL", L.mat["name"]), ("THICKNESS", f"{L.t:g} mm"), ("QTY", f"{it['qty']}"),
            ("FINISHED SIZE", f"{w_:.1f} x {h_:.1f} mm")]
    if L.type == "tube":
        info += [("TUBE SECTION", f"{L.rib_w:g} x {L.t:g} x {L.tube_t:g} wall"), ("CUT LENGTH", f"{w_:.1f} mm, square cut")]
    if it["kind"] == "trim":
        info += [("TRIM ANGLE", f"{L.trim_leg:g} x {L.trim_leg:g} x {L.trim_t:g}")]
    if L.type == "sides" and it["kind"] == "sheet":
        info += [("FLAT PATTERN", f"{it['flat'][0]:.1f} x {it['flat'][1]:.1f} mm"), ("WALL / FLANGE", f"{L.h:g} / {L.flange:g} mm (flange bent inward at top)")]
    if L.skirt:
        info += [("FLAT PATTERN", f"{it['flat'][0]:.1f} x {it['flat'][1]:.1f} mm"), ("SKIRT / FLANGE", f"{L.skirt:g} / {L.flange:g} mm"),
                 ("EDGES", ",".join(sorted(rep["edges"])) or "none (inner)")]
    if it["kind"] == "sheet":
        ma, mb = L.mat["max"]; info.append(("MAX SHEET", f"{max(ma, mb)} x {min(ma, mb)}  {'OK' if rep['fit'] else 'EXCEEDS'}"))
        info.append(("KEY TABS / POCKETS", f"{len(adds)} / {len(cuts)}  (100x25, clr 0.5)" if adds or cuts else "none"))
    yy = 680
    for a, v in info:
        txt(ax, tx, yy, a, 6, weight="bold"); txt(ax, tx + 90, yy, v, 6); yy -= 11
    if hrows:
        table(ax, tx, yy - 14, ["HOLE", "X", "Z", "DIA", "NOTE"], hrows[:28], [32, 44, 44, 30, 70], rh=9.5, size=5, title="HOLE SCHEDULE (from bottom-left corner)")
    txt(ax, 80, 168, f"DATUM: bottom-left corner of finished bounding box.  All dimensions mm.", 6)
    return fig, {"scale": N}

# ------------------------------------------------------------------ page assembly
def _content_pdf(fig):
    buf = io.BytesIO(); fig.savefig(buf, format="pdf"); plt.close(fig); buf.seek(0)
    return PdfReader(buf).pages[0]

def _titleblock_overlay(res, sheet_title, scale, rev="0"):
    cfg = res["cfg"]; buf = io.BytesIO(); c = canvas.Canvas(buf, pagesize=(A3W, A3H))
    def X(x): return TX + x * S
    def Y(y): return A3H - y * S
    def put(x, y, s, size=8, bold=False):
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size); c.drawString(X(x), Y(y), s)
    def cover(x0, y0, x1, y1):
        c.setFillColorRGB(1, 1, 1); c.rect(X(x0), Y(y1), (x1 - x0) * S, (y1 - y0) * S, stroke=0, fill=1); c.setFillColorRGB(0, 0, 0)
    w = weight_kg(res)
    put(722, 101, (cfg.get("project") or cfg["name"])[:28], 9, True)
    put(722, 116, sheet_title[:34], 7)
    put(705, 162, "1 UNIT", 8)
    cover(700, 181, 745, 188.5); put(701, 187.4, datetime.date.today().isoformat(), 5.8)
    put(716, 200.7, os.environ.get("DRAWN_BY", ""), 6)
    put(704, 214.6, (cfg.get("model") or cfg["name"])[:30], 6.5)
    cover(705.5, 222.5, 735, 233.5); put(706, 227.9, f"{w * 2.20462:.0f} LBS", 5.5); put(706, 232.2, f"{w:.0f} KG", 5.5)
    cover(776, 223.5, 792, 229); put(777.5, 228.2, f"1:{scale}" if scale else "NTS", 5.8)
    put(692, 260, "Metal / wood canopy - see layer stack on drawings", 5.5)
    c.save(); buf.seek(0)
    return PdfReader(buf).pages[0]

def make_sheet(res, fig, sheet_title, scale):
    tpl = PdfReader(TEMPLATE).pages[0]
    page = PageObject.create_blank_page(width=A3W, height=A3H)
    page.merge_transformed_page(tpl, Transformation().scale(S, S).translate(TX, 0))
    page.merge_transformed_page(_content_pdf(fig), Transformation().translate(AX0, AY0))
    page.merge_page(_titleblock_overlay(res, sheet_title, scale))
    return page

def make_pdf(res, out_path, max_part_sheets=200):
    w = PdfWriter()
    fig, meta = assembly_sheet(res); w.add_page(make_sheet(res, fig, "ASSEMBLY", meta["scale"]))
    fig, meta2 = layers_sheet(res); w.add_page(make_sheet(res, fig, "LAYER PLANS", None))
    items = part_rows(res)
    for it in items[:max_part_sheets]:
        fig, m = part_sheet(res, it); w.add_page(make_sheet(res, fig, f"ITEM {it['item']} - {it['layer'].name}", m["scale"]))
    w.write(out_path)
    return len(w.pages)

if __name__ == "__main__":
    import sys
    r = build(sys.argv[1]); print("pages", make_pdf(r, sys.argv[2]))
