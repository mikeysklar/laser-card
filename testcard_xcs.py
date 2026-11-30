# SPDX-FileCopyrightText: 2026 Mikey Sklar
# SPDX-License-Identifier: MIT
"""Blue-laser test card (.xcs) for stripping paint off a black metal business card.

Layout, in mm from the card's top-left corner (85.6 x 54 card):
  6 x 6 grid: speed down the side, power across the top, 1 pass, fixed density.
  Each cell: left half solid (does the paint come off cleanly?),
             right half 0.20 mm pitch checkerboard (do dots stay separate?).
  Bottom row at a mid setting: checker dot size 70/80/90 % of pitch,
             then density 150/200/300 lines/cm.

Writes <out>.xcs for xTool Creative Space (F1 Ultra, blue source) and
<out>.svg as a preview. stdlib only.
"""

import argparse
import json
import re
import time
import uuid
from pathlib import Path

HERE = Path(__file__).parent
GLYPHS = json.loads((HERE / "lato_glyphs.json").read_text())
CAP = GLYPHS["capHeight"]

# Narrowed around published 20 W blue-diode reports for black anodized cards:
# 50%/1000 mm/s (F1 Ultra, engravesettings.com), 70%/1000 mm/s (M2 20 W, Atomm),
# 50%/400 mm/s at 300 lines/cm (F1 Ultra, powder-coated metal, MakerFlo).
SPEEDS = [400, 600, 800, 1000, 1300, 1600]  # mm/s
POWERS = [40, 50, 60, 70, 80, 90]  # %
DENSITY = 200  # lines/cm (0.05 mm line spacing)
MID = dict(power=60, speed=1000)  # bottom-row setting, center of the reports
LABEL = dict(power=60, speed=800, density=200)  # labels

PITCH = 0.20
CELL_W, CELL_H, GAP = 7.0, 5.0, 1.0
X0, Y0 = 14.0, 7.0  # grid top-left
LAYER = "#2366ff"
COLOR = 0x2366FF


# ---------------------------------------------------------------- geometry

def rect_path(x, y, w, h):
    return f"M{x:.4f},{y:.4f}L{x + w:.4f},{y:.4f}L{x + w:.4f},{y + h:.4f}L{x:.4f},{y + h:.4f}Z"


def checker(x, y, w, h, fill, pitch=PITCH):
    """Checkerboard of square dots on the given pitch, dot = fill * pitch."""
    nx, ny = int(w / pitch), int(h / pitch)
    dot = pitch * fill
    inset = (pitch - dot) / 2
    return "".join(rect_path(x + i * pitch + inset, y + j * pitch + inset, dot, dot)
                   for j in range(ny) for i in range(nx) if (i + j) % 2 == 0)


def text_path(s, x, y, cap_mm, anchor="start"):
    """Text as filled outlines. (x, y) is the baseline start; y grows down."""
    k = cap_mm / CAP
    dot_adv = CAP * 0.35  # '.' is not in the borrowed font data, draw it as a square
    width = sum(dot_adv if c == "." else GLYPHS["glyphs"][c]["adv"] for c in s) * k
    if anchor == "middle":
        x -= width / 2
    elif anchor == "end":
        x -= width
    out, pen = [], x
    for c in s:
        if c == ".":
            sz = cap_mm * 0.16
            out.append(rect_path(pen + (dot_adv * k - sz) / 2, y - sz, sz, sz))
            pen += dot_adv * k
            continue
        g = GLYPHS["glyphs"][c]
        nums = iter(float(n) for n in re.findall(r"-?\d+\.?\d*(?:e-?\d+)?", g["d"]))

        def sub(m, pen=pen):
            cmd = m.group(1)
            n = {"M": 1, "L": 1, "Q": 2, "Z": 0}[cmd]
            pts = []
            for _ in range(n):
                px, py = next(nums), next(nums)
                pts.append(f"{pen + px * k:.4f},{y + py * k:.4f}")
            return cmd + " ".join(pts)

        out.append(re.sub(r"([MLQZ])[^MLQZ]*", sub, g["d"]))
        pen += g["adv"] * k
    return "".join(out)


def bbox(d):
    nums = [float(n) for n in re.findall(r"-?\d+\.?\d*(?:e-?\d+)?", d)]
    xs, ys = nums[0::2], nums[1::2]
    return min(xs), min(ys), max(xs), max(ys)


# ---------------------------------------------------------------- xcs objects

def base_display(kind, x0, y0, w, h, z, group):
    return {
        "id": str(uuid.uuid4()), "name": None, "type": kind,
        "x": x0, "y": y0, "angle": 0, "scale": {"x": 1, "y": 1}, "skew": {"x": 0, "y": 0},
        "pivot": {"x": 0, "y": 0}, "localSkew": {"x": 0, "y": 0},
        "offsetX": x0, "offsetY": y0, "lockRatio": False, "isClosePath": True, "zOrder": z,
        "sourceId": str(uuid.uuid4()), "groupTag": group, "layerTag": LAYER, "layerColor": LAYER,
        "visible": True, "originColor": "#000000", "enableTransform": True, "visibleState": True,
        "lockState": False, "resourceOrigin": "", "width": w, "height": h, "isFill": True,
        "lineColor": COLOR, "fillColor": COLOR,
    }


def path_display(d, z, group):
    x0, y0, x1, y1 = bbox(d)
    o = base_display("PATH", x0, y0, x1 - x0, y1 - y0, z, group)
    o.update({"points": [], "dPath": d, "fillRule": "nonzero", "graphicX": x0, "graphicY": y0,
              "isCompoundPath": d.count("M") > 1})
    return o


def settings(kind, power, speed, density, source="blue"):
    """source: "blue" (455 nm diode) or "red" (xTool's name for the 1064 nm fiber)."""
    return {
        "isFill": True, "type": kind, "processingType": "FILL_VECTOR_ENGRAVING",
        "data": {
            "VECTOR_CUTTING": {"materialType": "customize", "planType": source, "parameter": {"customize": {
                "processingLightSource": source, "power": 1, "speed": 16, "repeat": 1,
                "enableKerf": False, "kerfDistance": 0, "enableBreakPoint": False,
                "breakPointSize": 0.5, "breakPointCount": 2, "breakPointMode": "count",
                "breakPointDistance": 100, "breakPointPower": 0, "frequency": 30}}},
            "VECTOR_ENGRAVING": {"materialType": "customize", "planType": source, "parameter": {"customize": {
                "processingLightSource": source, "power": 1, "speed": 20, "repeat": 1,
                "frequency": 30, "enableKerf": False, "kerfDistance": 0}}},
            "FILL_VECTOR_ENGRAVING": {"materialType": "customize",
                                      "planType": "official" if source == "blue" else source,
                                      "parameter": {"customize": {
                "processingLightSource": source, "power": power, "speed": speed, "repeat": 1,
                "density": density, "bitmapScanMode": "zMode", "dotDuration": 10, "frequency": 30}}},
        },
        "processIgnore": False,
    }


# ---------------------------------------------------------------- layout

def build():
    items = []  # (d, power, speed, density)
    lab = (LABEL["power"], LABEL["speed"], LABEL["density"])

    def add(d, p, s, dens):
        items.append((d, p, s, dens))

    # axis titles and labels
    add(text_path("power %", X0 + 3 * (CELL_W + GAP) - GAP / 2, 3.2, 1.6, "middle"), *lab)
    add(text_path("mm/s", X0 - 1.2, Y0 - 0.9, 1.2, "end"), *lab)
    for i, p in enumerate(POWERS):
        add(text_path(str(p), X0 + i * (CELL_W + GAP) + CELL_W / 2, Y0 - 0.9, 1.2, "middle"), *lab)
    for j, s in enumerate(SPEEDS):
        add(text_path(str(s), X0 - 1.2, Y0 + j * (CELL_H + GAP) + CELL_H / 2 + 0.6, 1.2, "end"), *lab)

    # speed x power grid
    half = CELL_W / 2
    for j, s in enumerate(SPEEDS):
        for i, p in enumerate(POWERS):
            x = X0 + i * (CELL_W + GAP)
            y = Y0 + j * (CELL_H + GAP)
            add(rect_path(x, y, half - 0.2, CELL_H), p, s, DENSITY)
            add(checker(x + half + 0.2, y, half - 0.2, CELL_H, 0.80), p, s, DENSITY)

    # bottom row: dot size, then density, at the mid setting
    yb = Y0 + 6 * (CELL_H + GAP) + 1.0
    variants = [(0.70, DENSITY, "70"), (0.80, DENSITY, "80"), (0.90, DENSITY, "90"),
                (0.80, 150, "150"), (0.80, 200, "200"), (0.80, 300, "300")]
    for i, (fill, dens, tag) in enumerate(variants):
        x = X0 + i * (CELL_W + GAP)
        add(checker(x, yb, CELL_W, CELL_H - 1.0, fill), MID["power"], MID["speed"], dens)
        add(text_path(tag, x + CELL_W / 2, yb + CELL_H + 0.9, 1.2, "middle"), *lab)
    add(text_path("dots %", X0 - 1.2, yb + 2.4, 1.2, "end"), *lab)
    add(text_path("density", X0 + 3 * (CELL_W + GAP) + 3 * CELL_W + 2 * GAP + 1.2, yb + 2.4, 1.2), *lab)

    # right column: dot pitch fallback at the mid setting, 0.20 alongside for comparison
    xr, wr, hr = X0 + 6 * (CELL_W + GAP) + 2.0, 14.0, 8.0
    add(text_path("step mm", xr + wr / 2, Y0 - 0.9, 1.2, "middle"), *lab)
    for k, pitch in enumerate((0.20, 0.25, 0.30)):
        y = Y0 + k * (hr + 3.0)
        add(checker(xr, y, wr, hr, 0.80, pitch), MID["power"], MID["speed"], DENSITY)
        add(text_path(f"{pitch:.2f}", xr + wr / 2, y + hr + 1.8, 1.2, "middle"), *lab)
    return items


def write_xcs(items, out, title, thickness, source="blue"):
    group = "g-" + str(uuid.uuid4())
    canvas_id = str(uuid.uuid4())
    displays, smap = [], []
    for z, (d, p, s, dens) in enumerate(items, start=1):
        o = path_display(d, z, group)
        displays.append(o)
        smap.append([o["id"], settings("PATH", p, s, dens, source)])
    now = int(time.time() * 1000)
    doc = {
        "xtool_trace_id": str(uuid.uuid4()),
        "canvasId": canvas_id,
        "canvas": [{
            "id": canvas_id, "title": title,
            "layerData": {LAYER: {"name": "{layer} 1", "order": 1, "visible": True}},
            "groupData": {group: {"groupName": "", "groupTag": group, "visible": True,
                                  "enableTransform": True, "zOrder": len(items)}},
            "displays": displays,
        }],
        "extId": "F1Ultra",
        "device": {
            "id": "F1Ultra", "power": [20, 20],
            "data": {"dataType": "Map", "value": [[canvas_id, {
                "mode": "LASER_PLANE",
                "data": {"LASER_PLANE": {
                    "material": 0, "lightSourceMode": "blue", "thickness": thickness,
                    "perimeter": None, "diameter": None, "isProcessByLayer": False,
                    "pathPlanning": "auto", "fillPlanning": "separate", "dreedyTsp": False,
                    "avoidSmokeModal": False, "scanDirection": "topToBottom"}},
                "displays": {"dataType": "Map", "value": smap},
            }]]},
            "materialList": [], "materialTypeList": [],
        },
        "version": "2.0.117-beta", "created": now, "modify": now, "ua": "", "meta": [],
        "cover": "", "minRequiredVersion": "",
    }
    out.write_text(json.dumps(doc, separators=(",", ":")))


def write_svg(items, out):
    body = "\n".join(f'<path d="{d}" fill="#000"/>' for d, *_ in items)
    out.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="85.6mm" height="54mm" '
                   f'viewBox="0 0 85.6 54"><rect width="85.6" height="54" rx="3.2" fill="#fff" '
                   f'stroke="#f00" stroke-width="0.1"/>\n{body}\n</svg>\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--out", default="bluelaser_paint_testcard")
    ap.add_argument("--thickness", type=float, default=0.2,
                    help="card thickness in mm (default 0.2, xTool black card blanks are ~0.18-0.2)")
    a = ap.parse_args()
    items = build()
    out = Path(a.out)
    write_xcs(items, out.with_suffix(".xcs"), "Blue paint strip test", a.thickness)
    write_svg(items, out.with_suffix(".svg"))
    print(f"{len(items)} objects -> {out.with_suffix('.xcs')} and {out.with_suffix('.svg')}")


if __name__ == "__main__":
    main()
