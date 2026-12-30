#!/usr/bin/env python3
"""canopy_tool.py CONFIG.json [--dxf SHAPE.dxf|.dwg] [--step] [--pdf] [--out FOLDER] [--drawn-by XX]
Reads a config saved from the Canopy Builder web app (or hand-written), builds the layout, then writes
  <model>.step      assembly with named, coloured parts (needs cadquery)
  <model>_A3.pdf    A3 sheets on the title-block template: assembly, layer plans, one drawing per unique part
Custom shape: --dxf takes the closed outline, circles as holes, CUT_X / CUT_Z lines as section cuts."""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from canopy_core import load_config, build

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config"); ap.add_argument("--dxf"); ap.add_argument("--step", action="store_true"); ap.add_argument("--pdf", action="store_true")
    ap.add_argument("--out", default="."); ap.add_argument("--drawn-by", default="")
    a = ap.parse_args()
    cfg = json.load(open(a.config))
    if a.dxf:
        from canopy_dxf import load_outline
        cfg.update(load_outline(a.dxf))
    res = build(load_config(cfg))
    name = (res["cfg"].get("model") or res["cfg"]["name"]).replace(" ", "_")
    os.makedirs(a.out, exist_ok=True)
    for l in res["layers"]:
        print(f"{l.code:4} {l.name:22} {l.mat['name']:16} {l.t:7.2f} mm  " + (f"{len(l.panels)} panels" if l.type == "sheet" else f"{len(l.members)} ribs"))
    print("bolt holes:", len(res["holes"]))
    for w in res["warnings"]: print("WARNING:", w)
    if a.drawn_by: os.environ["DRAWN_BY"] = a.drawn_by
    if a.step or not a.pdf:
        from canopy_step import export_step
        p = os.path.join(a.out, name + ".step"); print("STEP:", p, export_step(res, p), "parts")
    if a.pdf or not a.step:
        from canopy_pdf import make_pdf
        p = os.path.join(a.out, name + "_A3.pdf"); print("PDF:", p, make_pdf(res, p), "A3 sheets")

if __name__ == "__main__":
    main()
