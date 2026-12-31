# Canopy Builder

Design a lighting canopy from a library of ready-made build-ups, then get the layout, dimensioned section details, cut list and fixings list.

## Web app (`index.html`)

Single file, no build step. Open it in a browser (three.js loads from a CDN for the 3D view).

1. Pick a canopy type: flat sheet, metal tray (tube frame and bottom sheet), tray with folded lip, tray with side sheets, stacked plywood, plywood with ribs, wood core with metal skin, metal core with wood skin, and more.
2. Set the size, or import a DXF shape (polyline, spline, ellipse, circle, or joined lines and arcs).
3. Choose materials (SS 304/316, MS, galvanised, aluminium, brass, copper, bronze, plywood, MDF, Dibond, acrylic, HPL), a few dimensions, and the fixings (blind rivet, screw, weld, through bolts, key locks).
4. Read the results: section details (scaled and dimensioned), 3D view, layer plans, exploded view, cut list with fixings, part drawings and a bend check for folded sheet.

mm and inch units, save and load config as JSON.

## Python tool (`tool/`)

Writes a STEP assembly and A3 PDF sheets from a saved config.

```
pip install cadquery ezdxf pypdf reportlab matplotlib
python tool/canopy_tool.py tool/cfg_tube.json --step --pdf --out output
```

Notes:

- `canopy_pdf.py` expects a title-block `template.pdf` next to it. That file is not included here. Without it, supply your own A3 template.
- The tool does not yet know the web app's fixings or folded custom shapes. It is reliable for plain rectangular builds only.

## Limits

- Sheet sizes, bend factors and press-brake forces are rules of thumb. Check them with your fabricator.
- Fixing counts are estimates from tube lengths and lip perimeter.
- Offsets for custom shapes are approximate at sharp inward corners.


## STEP export

The web app now writes a STEP assembly directly (Save STEP model): one named part per panel, tube, rib and rod, material colours, true cylindrical holes. Checked in OpenCascade: all solids valid.
