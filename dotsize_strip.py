# SPDX-FileCopyrightText: 2026 Mikey Sklar
# SPDX-License-Identifier: MIT
"""Dot-size test strip: find the drawn dot size that burns to the right size.

The laser burns past every drawn edge by about half its spot width, so drawn
dots come out bigger than drawn. This card has four small punch-card patches
of seeded random data at the same pitch and laser settings, each with a
different dot fill. Photograph the burned card and `measure` reports the bit
error rate for each fill, plus how well unburned cells separate from burned
ones. Pick the fill with zero (or near-zero) errors and the widest margin.

  python dotsize_strip.py make                 # writes dotsize_strip.xcs / .svg
  python dotsize_strip.py measure photo.jpg    # per-fill error rates
"""

import argparse
import random
import sys
from pathlib import Path

import punchcard as pc

# At 0.25 mm pitch, 0.80 fill burned dots wider than the pitch and closed every gap.
# The burn adds roughly 0.03-0.05 mm per edge, so bracket a burned dot of ~0.20 mm.
FILLS = [0.35, 0.45, 0.55, 0.65]
PITCH = 0.30
COLS, ROWS = 101, 41  # odd, like the real card; 30.3 x 12.3 mm
SEED = 4070
CENTERS = [(21.4, 14.0), (64.2, 14.0), (21.4, 40.0), (64.2, 40.0)]  # mm on the card


def patch_bits(k):
    rng = random.Random(SEED + k)
    return [rng.getrandbits(1) for _ in range((COLS - 2) * (ROWS - 2))]


def patch_grid(k):
    return pc.make_grid(patch_bits(k), COLS, ROWS)


def patch_elements(k, fill):
    """Band + four square fiducials + label, centered on CENTERS[k]."""
    cx, cy = CENTERS[k]
    w, h = COLS * PITCH, ROWS * PITCH
    x0, y0 = cx - w / 2, cy - h / 2
    fid, gap = 1.6, 0.8
    dot = PITCH * fill
    inset = (PITCH - dot) / 2
    els = [pc._sq(xx, yy, fid)
           for xx in (x0 - gap - fid, x0 + w + gap)
           for yy in (y0 - gap - fid, y0 + h + gap)]
    for y, row in enumerate(patch_grid(k)):
        d = "".join(pc._sq(x0 + x * PITCH + inset, y0 + y * PITCH + inset, dot)
                    for x, v in enumerate(row) if v)
        if d:
            els.append(d)
    label = f"fill {round(fill * 100)}  dot {dot:.3f} mm"
    els.append(pc.text_outline(label, pc.LOGO_FONT, 1.6, cx, y0 + h + gap + fid + 2.4))
    return els


def cmd_make(args):
    from testcard_xcs import write_xcs
    els = []
    for k, fill in enumerate(FILLS):
        els += patch_elements(k, fill)
    out = Path(args.out)
    out.with_suffix(".svg").write_text(pc.svg_card(els))
    write_xcs([(d, args.power, args.speed, args.density) for d in els], out.with_suffix(".xcs"),
              "Dot size strip", args.thickness)
    print(f"pitch {PITCH} mm, fills {FILLS}, blue {args.power}% {args.speed} mm/s "
          f"{args.density} lines/cm, card {args.thickness} mm")
    print(f"wrote {out.with_suffix('.xcs')} and {out.with_suffix('.svg')}")


# ---------------------------------------------------------------- measure

FID, GAP = 1.6, 0.8


def patch_origin(k):
    cx, cy = CENTERS[k]
    return cx - COLS * PITCH / 2, cy - ROWS * PITCH / 2


def strip_patches():
    """This strip's patches as (x0, y0, pitch, cols, rows) in mm."""
    return [(*patch_origin(k), PITCH, COLS, ROWS) for k in range(4)]


def fid_layout(patches=None):
    """Centers (mm) of every patch's 4 fiducials, and the 4 outermost in TL, TR, BR, BL order."""
    pts = []
    for x0, y0, pitch, cols, rows in patches or strip_patches():
        for xx in (x0 - GAP - FID / 2, x0 + cols * pitch + GAP + FID / 2):
            for yy in (y0 - GAP - FID / 2, y0 + rows * pitch + GAP + FID / 2):
                pts.append((xx, yy))
    pts = pc.np.array(pts, pc.np.float32)
    s, d = pts.sum(1), pts[:, 0] - pts[:, 1]
    outer = pts[[s.argmin(), d.argmax(), s.argmax(), d.argmin()]]
    return pts, outer


def _fid_blobs(gray):
    """Solid, square-ish bright blobs of a common size: the fiducials."""
    np, cv2 = pc.np, pc.cv2
    b = pc._binarize(gray, sigma=max(gray.shape) / 40)
    n, labels, st, cents = cv2.connectedComponentsWithStats(b, connectivity=8)
    cand = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if a < 100 or a > 0.01 * b.size or not (0.6 < w / h < 1.67):
            continue
        # solidity against the rotated bounding box, so tilted photos still pass
        ys_, xs_ = np.nonzero(labels[y:y + h, x:x + w] == i)
        (_, _), (rw, rh), _ = cv2.minAreaRect(np.column_stack([xs_, ys_]).astype(np.float32))
        if rw * rh == 0 or a / (rw * rh) < 0.8 or not (0.75 < rw / rh < 1.33):
            continue
        # a fiducial has 0.8 mm of bare card around it; merged data dots do not
        m = int(max(w, h) * 0.35)
        ys, xs = slice(max(0, y - m), y + h + m), slice(max(0, x - m), x + w + m)
        ring = (b[ys, xs] > 0) & (labels[ys, xs] != i)
        if ring.mean() > 0.05:
            continue
        cand.append((a, cents[i]))
    if len(cand) < 4:
        raise SystemExit(f"found {len(cand)} fiducial-like blobs, need 16")
    areas = np.array([a for a, _ in cand], float)
    # fiducials: the largest blob size shared by at least 12 blobs (within +-35%);
    # isolated data dots can be more numerous but are much smaller
    a0 = None
    for a in sorted(areas, reverse=True):
        if ((areas > a * 0.65) & (areas < a * 1.35)).sum() >= 12:
            a0 = a
            break
    if a0 is None:
        raise SystemExit("no group of fiducial-sized blobs found")
    return np.array([c for a, c in cand if a0 * 0.65 < a < a0 * 1.35], np.float32)


def _fit(blobs, patches=None):
    """Homography card-mm -> photo px, from the outer fiducials, refined with all of them."""
    np, cv2 = pc.np, pc.cv2
    layout, outer = fid_layout(patches)
    # first guess: the rotated bounding box of all fiducials stands in for the outer four
    # (it keeps its extent even if one corner fiducial is missed), ordered clockwise
    # starting on a long side to match TL, TR, BR, BL
    img_outer = cv2.boxPoints(cv2.minAreaRect(blobs)).astype(np.float32)
    cen = img_outer.mean(0)
    img_outer = img_outer[np.argsort(np.arctan2(img_outer[:, 1] - cen[1], img_outer[:, 0] - cen[0]))]
    if np.hypot(*(img_outer[1] - img_outer[0])) < np.hypot(*(img_outer[2] - img_outer[1])):
        img_outer = np.roll(img_outer, -1, axis=0)
    fits = []
    for rot in (0, 2):  # card upright or upside down in the photo
        h = cv2.getPerspectiveTransform(outer, np.roll(img_outer, -rot, axis=0))
        n = 0
        for _ in range(3):  # match every layout fiducial to its nearest blob, refit, repeat
            proj = cv2.perspectiveTransform(layout[None], h)[0]
            tol = 0.3 * np.hypot(*(proj[0] - proj[1]))
            src, dst = [], []
            for p, q in zip(layout, proj):
                dist = np.hypot(*(blobs - q).T)
                if dist.min() < tol:
                    src.append(p)
                    dst.append(blobs[dist.argmin()])
            if len(src) < 8:
                break
            h, _ = cv2.findHomography(np.array(src), np.array(dst), cv2.RANSAC, 5.0)
            n = len(src)
        if n >= 8:
            fits.append((n, h))
    if not fits:
        raise SystemExit("could not match fiducials to the strip layout")
    return [h for _, h in fits]


def _patch_h(blobs, h, k, patches=None):
    """Refit h to patch k's own four fiducials, so a bent card or lens distortion
    only has to stay straight across one patch. Falls back to h if one is missing."""
    np, cv2 = pc.np, pc.cv2
    lay, _ = fid_layout([(patches or strip_patches())[k]])
    proj = cv2.perspectiveTransform(lay[None], h)[0]
    tol = 0.5 * np.hypot(*np.ptp(cv2.perspectiveTransform(
        np.float32([[[0, 0], [FID + GAP, 0]]]), h)[0], 0))
    dst = []
    for q in proj:
        dist = np.hypot(*(blobs - q).T)
        if dist.min() > tol:
            return h
        dst.append(blobs[dist.argmin()])
    return cv2.getPerspectiveTransform(lay, np.array(dst, np.float32))


def _sample_patch(gray, h, k, patches=None, blobs=None):
    """Brightness at every interior cell center of patch k, and thresholded bits.
    With blobs, h is refit to the patch's own fiducials first."""
    np, cv2 = pc.np, pc.cv2
    if blobs is not None:
        h = _patch_h(blobs, h, k, patches)
    x0, y0, pitch, cols, rows = (patches or strip_patches())[k]
    jj, ii = np.mgrid[1:rows - 1, 1:cols - 1]
    mm = np.stack([x0 + (ii + 0.5) * pitch, y0 + (jj + 0.5) * pitch], -1).reshape(-1, 2)
    px = cv2.perspectiveTransform(mm[None].astype(np.float32), h)[0]
    cell = np.hypot(*(px[1] - px[0]))
    r = max(1, int(cell * 0.25))
    f = cv2.blur(gray.astype(np.float32), (2 * r + 1, 2 * r + 1))
    xi = np.clip(np.round(px[:, 0]).astype(int), 0, gray.shape[1] - 1)
    yi = np.clip(np.round(px[:, 1]).astype(int), 0, gray.shape[0] - 1)
    v = f[yi, xi].reshape(rows - 2, cols - 2)
    thresh = cv2.blur(v, (15, 15), borderType=cv2.BORDER_REFLECT)
    return v, (v > thresh).astype(np.uint8), cell


def cmd_measure(args):
    np, cv2 = pc.np, pc.cv2
    gray = cv2.imread(args.image, cv2.IMREAD_GRAYSCALE)
    if gray is None:
        sys.exit(f"cannot read {args.image}")
    if args.dark_marks:
        gray = 255 - gray
    blobs = _fid_blobs(gray)
    truths = [np.array(patch_grid(k), np.uint8)[1:-1, 1:-1] for k in range(4)]
    best = None
    for h in _fit(blobs):  # pick the orientation whose bits match the known data
        res = [_sample_patch(gray, h, k, blobs=blobs) for k in range(4)]
        tot = sum((bits != t).mean() for (_, bits, _), t in zip(res, truths))
        if best is None or tot < best[0]:
            best = (tot, res)
    _, res = best

    print(f"found {len(blobs)} fiducials, ~{res[0][2]:.1f} px per cell\n")
    print(f"{'fill':>5} {'drawn dot':>10} {'bit errors':>11} {'isolated gap open':>18}")
    for k, fill in enumerate(FILLS):
        v, bits, _ = res[k]
        err, gap_open = score(v, bits, truths[k])
        print(f"{fill:5.2f} {PITCH * fill:8.3f}mm {err:10.1%} {gap_open:17.0%}")
    print(LEGEND)


LEGEND = ("\nbit errors: under ~3% decodes with the card's error correction (limit ~6%).\n"
          "isolated gap open: an unmarked cell with four marked neighbors, 100% = as clear as "
          "an unmarked cluster, 0% = filled in.")


def score(v, bits, t):
    """Bit error rate, and how open isolated unmarked cells stay (1.0 = fully open)."""
    np = pc.np
    tp = np.pad(t, 1)
    nb4 = tp[:-2, 1:-1] + tp[2:, 1:-1] + tp[1:-1, :-2] + tp[1:-1, 2:]
    on, off_iso = v[t == 1].mean(), v[(t == 0) & (nb4 == 4)].mean()
    off_clu = v[(t == 0) & (nb4 == 0)].mean()
    gap_open = (on - off_iso) / (on - off_clu) if on != off_clu else 0.0
    return (bits != t).mean(), gap_open


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("-o", "--out", default="dotsize_strip")
    m.add_argument("--power", type=int, default=80)
    m.add_argument("--speed", type=int, default=1600)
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
