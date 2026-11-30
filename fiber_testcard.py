# SPDX-FileCopyrightText: 2026 Mikey Sklar
# SPDX-License-Identifier: MIT
"""Fiber-laser test card (.xcs) for the black metal business card, F1 Ultra.

The power x speed range is xTool's own test matrix for this card (material
985, "1/64in (0.2mm) Black Metal Business Card"), centered on its F1 Ultra
fiber fill preset of 70%, 2000 mm/s, 200 lines/cm, 30 kHz.

Layout, in mm from the card's top-left corner (85.6 x 54 card):
  5 x 5 grid: speed down the side, power across the top, 200 lines/cm.
  Each cell: solid patch (does the coating come off cleanly?), then seeded
             random dots at 0.20 and 0.15 mm pitch, dots 50% of pitch
             (do isolated unburned cells survive?).
  Bottom row at the preset: density 150/200/300 lines/cm on 0.15 pitch dots,
             then 0.12/0.10 mm pitch dots at 300 lines/cm.

Writes <out>.xcs (fiber source) and <out>.svg as a preview.
"""

import argparse
import random
from pathlib import Path

from testcard_xcs import checker, rect_path, text_path, write_svg, write_xcs  # noqa: F401

POWERS = [50, 60, 70, 80, 90]  # %
SPEEDS = [1000, 1500, 2000, 2500, 3000]  # mm/s
DENSITY = 200  # lines/cm, xTool's preset
PRESET = dict(power=70, speed=2000)
LABEL = (70, 2000, 200)
FILL = 0.50
SEED = 1064

X0, Y0 = 12.0, 6.5  # grid top-left
CELL_W, CELL_H, GAP_X, GAP_Y = 13.4, 6.4, 1.0, 0.9
SOLID_W, DOT_GAP = 2.4, 0.5


def random_dots(x, y, w, h, pitch, fill, seed):
    """Seeded random dot field: same bits every run, so a photo can be scored later."""
    rng = random.Random(seed)
    nx, ny = int(w / pitch + 1e-6), int(h / pitch + 1e-6)
    dot = pitch * fill
    inset = (pitch - dot) / 2
    return "".join(rect_path(x + i * pitch + inset, y + j * pitch + inset, dot, dot)
                   for j in range(ny) for i in range(nx) if rng.getrandbits(1))


def build():
    items = []
    add = lambda d, p, s, dens: items.append((d, p, s, dens))  # noqa: E731

    grid_w = 5 * CELL_W + 4 * GAP_X
    add(text_path("power %", X0 + grid_w / 2, 3.0, 1.5, "middle"), *LABEL)
    add(text_path("mm/s", X0 - 1.0, Y0 - 0.8, 1.1, "end"), *LABEL)
    for i, p in enumerate(POWERS):
        add(text_path(str(p), X0 + i * (CELL_W + GAP_X) + CELL_W / 2, Y0 - 0.8, 1.1, "middle"), *LABEL)
    for j, s in enumerate(SPEEDS):
        add(text_path(str(s), X0 - 1.0, Y0 + j * (CELL_H + GAP_Y) + CELL_H / 2 + 0.55, 1.1, "end"),
            *LABEL)

    # each cell: solid | 0.20 pitch dots | 0.15 pitch dots
    dots_w = (CELL_W - SOLID_W - 2 * DOT_GAP) / 2
    seed = SEED
    for j, s in enumerate(SPEEDS):
        for i, p in enumerate(POWERS):
            x = X0 + i * (CELL_W + GAP_X)
            y = Y0 + j * (CELL_H + GAP_Y)
            add(rect_path(x, y, SOLID_W, CELL_H), p, s, DENSITY)
            xd = x + SOLID_W + DOT_GAP
            for pitch in (0.20, 0.15):
                add(random_dots(xd, y, dots_w, CELL_H, pitch, FILL, seed), p, s, DENSITY)
                xd += dots_w + DOT_GAP
                seed += 1

    # bottom row at the preset: density, then finer pitch
    yb = Y0 + 5 * (CELL_H + GAP_Y) + 0.6
    hb, wb, gb = 4.6, 10.6, 1.0
    variants = [(0.15, 150, "150"), (0.15, 200, "200"), (0.15, 300, "300"),
                (0.12, 300, "0.12"), (0.10, 300, "0.10")]
    xb = X0 + 4.0
    for k, (pitch, dens, tag) in enumerate(variants):
        x = xb + k * (wb + gb) + (2.0 if k >= 3 else 0.0)
        add(random_dots(x, yb, wb, hb, pitch, FILL, seed), PRESET["power"], PRESET["speed"], dens)
        add(text_path(tag, x + wb / 2, yb + hb + 1.5, 1.1, "middle"), *LABEL)
        seed += 1
    add(text_path("density", xb - 1.0, yb + hb / 2 + 0.55, 1.1, "end"), *LABEL)
    x_step = xb + 5 * (wb + gb) + 2.0 + 0.6
    add(text_path("step", x_step, yb + hb / 2 + 0.55, 1.1), *LABEL)
    return items


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--out", default="fiber_testcard")
    ap.add_argument("--thickness", type=float, default=0.2)
    a = ap.parse_args()
    items = build()
    out = Path(a.out)
    write_xcs(items, out.with_suffix(".xcs"), "Fiber black card test", a.thickness, source="red")
    write_svg(items, out.with_suffix(".svg"))
    print(f"{len(items)} objects -> {out.with_suffix('.xcs')} and {out.with_suffix('.svg')}")


if __name__ == "__main__":
    main()
