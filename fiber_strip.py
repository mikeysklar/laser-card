# SPDX-FileCopyrightText: 2026 Mikey Sklar
# SPDX-License-Identifier: MIT
"""Fiber dot-size strip: how small a dot grid the fiber laser can burn and a phone can read.

Six patches of seeded random data with fiducials, all at one fiber setting
(xTool's preset for this card: 70%, 2000 mm/s, 200 lines/cm). Pitch of 0.15,
0.18 and 0.20 mm across, drawn dots of 35% and 45% of pitch down. The fiber
test card burned 0.15 mm pitch, 50% dots to about 70% of pitch, so these fills
aim for a burned dot near 50-60% of pitch.

  python fiber_strip.py make                 # fiber_strip.xcs (+ .svg preview)
  python fiber_strip.py measure photo.jpg    # per-patch error rates
"""

import argparse
import random
import sys
from pathlib import Path

import dotsize_strip as ds
import punchcard as pc

PITCHES = [0.15, 0.18, 0.20]  # mm
FILLS = [0.35, 0.45]  # drawn dot / pitch, one per row
DATA_W, DATA_H = 20.0, 15.0  # mm, per patch
COL_CX = [15.2, 42.8, 70.4]
ROW_CY = [12.4, 38.4]
SEED = 1064 + 100


def odd(n):
    return n if n % 2 else n - 1


def patches():
    """[(x0, y0, pitch, cols, rows, dot)] in card mm, row-major (fill rows, pitch columns)."""
    out = []
    for cy, fill in zip(ROW_CY, FILLS):
        for cx, pitch in zip(COL_CX, PITCHES):
            cols, rows = odd(int(DATA_W / pitch)), odd(int(DATA_H / pitch))
            out.append((cx - cols * pitch / 2, cy - rows * pitch / 2, pitch, cols, rows,
                        pitch * fill))
    return out


def geom():
    return [p[:5] for p in patches()]


def truth(k):
    x0, y0, pitch, cols, rows, dot = patches()[k]
    rng = random.Random(SEED + k)
    bits = [rng.getrandbits(1) for _ in range((cols - 2) * (rows - 2))]
    return pc.make_grid(bits, cols, rows)


def elements():
    els = []
    f, g = ds.FID, ds.GAP
    for k, (x0, y0, pitch, cols, rows, dot) in enumerate(patches()):
        w, h = cols * pitch, rows * pitch
        els += [pc._sq(xx, yy, f) for xx in (x0 - g - f, x0 + w + g) for yy in (y0 - g - f, y0 + h + g)]
        inset = (pitch - dot) / 2
        for y, row in enumerate(truth(k)):
            d = "".join(pc._sq(x0 + x * pitch + inset, y0 + y * pitch + inset, dot)
                        for x, v in enumerate(row) if v)
            if d:
                els.append(d)
        label = f"step {pitch:.2f}  dot {dot:.3f} mm"
        els.append(pc.text_outline(label, pc.LOGO_FONT, 1.4, x0 + w / 2, y0 + h + g + f + 2.0))
    return els


def cmd_make(args):
    from testcard_xcs import write_xcs
    els = elements()
    out = Path(args.out)
    out.with_suffix(".svg").write_text(pc.svg_card(els))
    write_xcs([(d, args.power, args.speed, args.density) for d in els], out.with_suffix(".xcs"),
              "Fiber dot size strip", args.thickness, source="red")
    for x0, y0, pitch, cols, rows, dot in patches():
        print(f"step {pitch:.2f} mm  dot {dot:.3f} mm  {cols} x {rows}")
    print(f"fiber {args.power}% {args.speed} mm/s {args.density} lines/cm, card {args.thickness} mm")
    print(f"wrote {out.with_suffix('.xcs')} and {out.with_suffix('.svg')}")


def cmd_measure(args):
    np, cv2 = pc.np, pc.cv2
    gray = cv2.imread(args.image, cv2.IMREAD_GRAYSCALE)
    if gray is None:
        sys.exit(f"cannot read {args.image}")
    if args.dark_marks:
        gray = 255 - gray
    g = geom()
    blobs = ds._fid_blobs(gray)
    truths = [np.array(truth(k), np.uint8)[1:-1, 1:-1] for k in range(len(g))]
    best = None
    for h in ds._fit(blobs, g):  # pick the orientation whose bits match the known data
        res = [ds._sample_patch(gray, h, k, g, blobs) for k in range(len(g))]
        tot = sum((bits != t).mean() for (_, bits, _), t in zip(res, truths))
        if best is None or tot < best[0]:
            best = (tot, res)
    _, res = best
    print(f"found {len(blobs)} fiducials\n")
    print(f"{'step':>6} {'dot':>7} {'px/cell':>8} {'bit errors':>11} {'isolated gap open':>18}")
    for (x0, y0, pitch, cols, rows, dot), (v, bits, cell), t in zip(patches(), res, truths):
        err, gap_open = ds.score(v, bits, t)
        print(f"{pitch:6.2f} {dot:7.3f} {cell:8.1f} {err:10.1%} {gap_open:17.0%}")
    print(ds.LEGEND)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("-o", "--out", default="fiber_strip")
    m.add_argument("--power", type=int, default=70)
    m.add_argument("--speed", type=int, default=2000)
    m.add_argument("--density", type=int, default=200)
    m.add_argument("--thickness", type=float, default=0.2)
    m.set_defaults(func=cmd_make)
    me = sub.add_parser("measure")
    me.add_argument("image")
    me.add_argument("--dark-marks", action="store_true", help="burned areas are darker than the card")
    me.set_defaults(func=cmd_measure)
    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
