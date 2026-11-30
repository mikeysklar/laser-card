# SPDX-FileCopyrightText: 2026 Mikey Sklar
# SPDX-License-Identifier: MIT
"""Inkjet dot-size strip: how small a printed dot grid a phone photo can read.

A business-card-sized block (85.6 x 54 mm) on a Letter page, so it is
photographed at the same distance as a real card. Six patches of seeded random
data: pitch of 4, 5 and 6 printer pixels at 600 dpi (0.169, 0.212, 0.254 mm)
across, dots about 50% and 75% of pitch down. Every dot edge lands on the
600 dpi grid (and so on 1200 and 300 dpi too) to avoid rounding jitter.

Print at 100% / Actual size, best quality, black ink only. Check the 50 mm bar
with a ruler. Then photograph the block filling most of the frame.

  python inkjet_strip.py make                 # inkjet_strip.pdf (+ .svg preview)
  python inkjet_strip.py measure photo.jpg    # per-patch error rates
"""

import argparse
import random
import subprocess
import sys
from pathlib import Path

import dotsize_strip as ds
import punchcard as pc

PX = 25.4 / 600  # one 600 dpi printer pixel, mm
PITCH_PX = [4, 5, 6]
DOT_PX = [[2, 3, 3], [3, 4, 4]]  # dot size in printer pixels: ~50% row, ~75% row
DATA_W, DATA_H = 22.0, 16.0  # mm, per patch
COL_CX = [14.27, 42.8, 71.33]
ROW_CY = [12.5, 39.0]
SEED = 600
CARD_AT = (25.4, 25.4)  # card block on the Letter page, 1 inch from the corner


def snap(v):
    return round(v / PX) * PX


def odd(n):
    return n if n % 2 else n - 1


def patches():
    """[(x0, y0, pitch, cols, rows, dot)] in card mm, row-major (dot-size rows, pitch columns)."""
    out = []
    for cy, dots in zip(ROW_CY, DOT_PX):
        for cpx, cx, dpx in zip(PITCH_PX, COL_CX, dots):
            pitch, dot = cpx * PX, dpx * PX
            cols, rows = odd(int(DATA_W / pitch)), odd(int(DATA_H / pitch))
            out.append((snap(cx - cols * pitch / 2), snap(cy - rows * pitch / 2), pitch, cols, rows,
                        dot))
    return out


def geom():
    return [p[:5] for p in patches()]


def truth(k):
    x0, y0, pitch, cols, rows, dot = patches()[k]
    rng = random.Random(SEED + k)
    bits = [rng.getrandbits(1) for _ in range((cols - 2) * (rows - 2))]
    return pc.make_grid(bits, cols, rows)


def card_svg_body():
    els, labels = [], []
    for k, (x0, y0, pitch, cols, rows, dot) in enumerate(patches()):
        w, h = cols * pitch, rows * pitch
        f, g = ds.FID, ds.GAP
        els += [pc._sq(xx, yy, f) for xx in (x0 - g - f, x0 + w + g) for yy in (y0 - g - f, y0 + h + g)]
        inset = snap((pitch - dot) / 2)
        for y, row in enumerate(truth(k)):
            d = "".join(pc._sq(x0 + x * pitch + inset, y0 + y * pitch + inset, dot)
                        for x, v in enumerate(row) if v)
            if d:
                els.append(d)
        labels.append((x0 + w / 2, y0 + h + g + f + 1.9,
                       f"step {pitch:.3f}  dot {dot:.3f} mm"))
    body = "".join(f'<path d="{d}"/>' for d in els)
    text = "".join(f'<text x="{x:.3f}" y="{y:.3f}" text-anchor="middle">{t}</text>'
                   for x, y, t in labels)
    return (f'<g fill="#000">{body}</g>'
            f'<g font-family="Helvetica, Arial" font-size="1.7" fill="#000">{text}</g>')


def cmd_make(args):
    body = card_svg_body()
    out = Path(args.out)
    # card-sized preview (also what tools/simulate.py expects)
    out.with_suffix(".svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="85.6mm" height="54mm" viewBox="0 0 85.6 54">'
        f'<rect width="85.6" height="54" fill="#fff"/>{body}</svg>\n')
    # Letter page: card outline, 50 mm check bar, instructions
    cx, cy = CARD_AT
    bar_y = cy + 54 + 14
    ticks = "".join(f'<rect x="{cx + i * 10 - 0.15:.2f}" y="{bar_y - 2:.2f}" width="0.3" height="2"/>'
                    for i in range(6))
    page = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="8.5in" height="11in" viewBox="0 0 215.9 279.4">'
        '<rect width="215.9" height="279.4" fill="#fff"/>'
        f'<g transform="translate({cx},{cy})">{body}'
        '<rect width="85.6" height="54" rx="3.2" fill="none" stroke="#999" stroke-width="0.15"/></g>'
        f'<g fill="#000">{ticks}<rect x="{cx:.2f}" y="{bar_y:.2f}" width="50" height="0.3"/></g>'
        '<g font-family="Helvetica, Arial" font-size="3.2" fill="#000">'
        f'<text x="{cx}" y="{cy - 6}">laser-card inkjet dot strip</text>'
        f'<text x="{cx + 52}" y="{bar_y + 1}">50 mm (check with a ruler)</text>'
        f'<text x="{cx}" y="{bar_y + 10}">Print at 100% / Actual size, best quality, black ink only.</text>'
        f'<text x="{cx}" y="{bar_y + 15}">Photograph the card outline filling most of the frame, '
        'then run: python inkjet_strip.py measure photo.jpg</text>'
        '</g></svg>\n')
    page_svg = out.with_name(out.name + "_page.svg")
    page_svg.write_text(page)
    subprocess.run(["rsvg-convert", "-f", "pdf", "-o", str(out.with_suffix(".pdf")), str(page_svg)],
                   check=True)
    page_svg.unlink()
    for x0, y0, pitch, cols, rows, dot in patches():
        print(f"step {pitch:.3f} mm ({pitch / PX:.0f} px)  dot {dot:.3f} mm ({dot / PX:.0f} px)  "
              f"{cols} x {rows}")
    print(f"wrote {out.with_suffix('.pdf')} and {out.with_suffix('.svg')}")


def cmd_measure(args):
    np, cv2 = pc.np, pc.cv2
    gray = cv2.imread(args.image, cv2.IMREAD_GRAYSCALE)
    if gray is None:
        sys.exit(f"cannot read {args.image}")
    if not args.bright_marks:
        gray = 255 - gray  # ink is dark on white paper
    g = geom()
    blobs = ds._fid_blobs(gray)
    truths = [np.array(truth(k), np.uint8)[1:-1, 1:-1] for k in range(len(g))]
    best = None
    for h in ds._fit(blobs, g):
        res = [ds._sample_patch(gray, h, k, g, blobs) for k in range(len(g))]
        tot = sum((bits != t).mean() for (_, bits, _), t in zip(res, truths))
        if best is None or tot < best[0]:
            best = (tot, res)
    _, res = best
    print(f"found {len(blobs)} fiducials\n")
    print(f"{'step':>7} {'dot':>7} {'px/cell':>8} {'bit errors':>11} {'isolated gap open':>18}")
    for (x0, y0, pitch, cols, rows, dot), (v, bits, cell), t in zip(patches(), res, truths):
        err, gap_open = ds.score(v, bits, t)
        print(f"{pitch:7.3f} {dot:7.3f} {cell:8.1f} {err:10.1%} {gap_open:17.0%}")
    print(ds.LEGEND)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("-o", "--out", default="inkjet_strip")
    m.set_defaults(func=cmd_make)
    me = sub.add_parser("measure")
    me.add_argument("image")
    me.add_argument("--bright-marks", action="store_true", help="marks are lighter than the background")
    me.set_defaults(func=cmd_measure)
    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
