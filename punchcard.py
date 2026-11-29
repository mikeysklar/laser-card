# SPDX-FileCopyrightText: 2026 Mikey Sklar
# SPDX-License-Identifier: MIT
"""Laser punch card: store a small file as a dot grid on a black metal business card.

encode: file -> gzip -> header + Reed-Solomon (interleaved) -> whitened bits -> SVG
decode: phone photo -> fiducials -> perspective fix -> timing tracks -> bits -> RS -> file

Grid layout (C cols x R rows, both odd, one cell = --pitch mm):
  left column and bottom row are solid (L finder)
  top row and right column alternate on/off (timing tracks)
  interior cells hold data, row-major, 1 = burn (black removed)
Four corner fiducials sit outside the grid; the top-left one is a ring with a
center dot so the decoder can tell which way up the card is.
"""

import argparse
import gzip
import struct
import sys
import zlib
from pathlib import Path

from reedsolo import RSCodec

try:  # only decode needs these
    import cv2
    import numpy as np
except ImportError:
    cv2 = np = None

MAGIC = b"PC"
VERSION = 1
RS_N, RS_NSYM = 255, 32  # 223 data bytes per block, fixes up to 16 bad bytes each
RS_K = RS_N - RS_NSYM

CARD_W, CARD_H = 85.6, 54.0  # mm, ISO/IEC 7810 ID-1


def whiten(bits):
    """XOR with a fixed 16-bit LFSR stream so blank data still has dots."""
    lfsr = 0xACE1
    out = bytearray(len(bits))
    for i, b in enumerate(bits):
        out[i] = b ^ (lfsr & 1)
        bit = ((lfsr >> 0) ^ (lfsr >> 2) ^ (lfsr >> 3) ^ (lfsr >> 5)) & 1
        lfsr = (lfsr >> 1) | (bit << 15)
    return out


def build_payload(path):
    raw = path.read_bytes()
    gz = gzip.compress(raw, compresslevel=9, mtime=0)
    name = path.name.encode()[:255]
    header = MAGIC + bytes([VERSION, len(name)]) + name
    header += struct.pack("<II", len(gz), zlib.crc32(raw))
    return raw, header + gz


def rs_interleave(payload):
    """Split into RS blocks and interleave byte-wise so a scratch hits many blocks."""
    nblocks = -(-len(payload) // RS_K)
    padded = payload + bytes(nblocks * RS_K - len(payload))
    rsc = RSCodec(RS_NSYM, nsize=RS_N)
    blocks = [bytes(rsc.encode(padded[i * RS_K:(i + 1) * RS_K])) for i in range(nblocks)]
    return bytes(blocks[b][i] for i in range(RS_N) for b in range(nblocks)), nblocks


def layout(nbits, max_cols):
    """Pick odd C, R so the interior holds nbits, keeping the band as wide as allowed."""
    cols = max_cols if max_cols % 2 else max_cols - 1
    rows = -(-nbits // (cols - 2)) + 2
    rows += 1 - rows % 2
    # shrink width back down while the row count stays the same
    while cols > 5 and (cols - 4) * (rows - 2) >= nbits:
        cols -= 2
    return cols, rows


def make_grid(databits, cols, rows):
    grid = [[0] * cols for _ in range(rows)]
    for y in range(rows):
        grid[y][0] = 1
        grid[y][cols - 1] = 1 if y % 2 == 0 else 0
    for x in range(cols):
        grid[rows - 1][x] = 1
        grid[0][x] = 1 if x % 2 == 0 else 0
    it = iter(databits)
    for y in range(1, rows - 1):
        for x in range(1, cols - 1):
            grid[y][x] = next(it, 0)
    return grid


LOGO_FONT = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
CAPTION_FONT = "/System/Library/Fonts/Menlo.ttc"


def _sq(x, y, s):
    return f"M{x:.4f},{y:.4f}L{x + s:.4f},{y:.4f}L{x + s:.4f},{y + s:.4f}L{x:.4f},{y + s:.4f}Z"


def _circle(cx, cy, r, ccw=False, n=48):
    import math
    pts = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n))
           for i in range(n)]
    if ccw:
        pts.reverse()
    return "M" + "L".join(f"{x:.4f},{y:.4f}" for x, y in pts) + "Z"


def text_outline(text, font_file, size_mm, cx, baseline):
    """Text centered on cx as filled outlines (M/L/C/Q/Z only), so no font is needed downstream."""
    from fontTools.pens.basePen import BasePen
    from fontTools.ttLib import TTFont

    f = TTFont(font_file, fontNumber=0)
    gs, cmap = f.getGlyphSet(), f.getBestCmap()
    k = size_mm / f["head"].unitsPerEm
    names = [cmap[ord(c)] for c in text]
    pen_x = cx - sum(gs[n].width for n in names) * k / 2
    out = []

    class Pen(BasePen):
        def p(self, pt):
            return f"{pen_x + pt[0] * k:.4f},{baseline - pt[1] * k:.4f}"

        def _moveTo(self, pt):
            out.append("M" + self.p(pt))

        def _lineTo(self, pt):
            out.append("L" + self.p(pt))

        def _curveToOne(self, a, b, c):
            out.append("C" + " ".join(map(self.p, (a, b, c))))

        def _qCurveToOne(self, a, b):
            out.append("Q" + " ".join(map(self.p, (a, b))))

        def _closePath(self):
            out.append("Z")

    for n in names:
        gs[n].draw(Pen(gs))
        pen_x += gs[n].width * k
    return "".join(out)


def card_elements(grid, pitch, fill, logo, caption):
    """Everything to burn, as SVG path strings in card mm. One path per data row."""
    rows, cols = len(grid), len(grid[0])
    band_w, band_h = cols * pitch, rows * pitch
    fid = 1.6  # fiducial size, mm
    gap = 0.8  # gap between grid and fiducial
    x0 = (CARD_W - band_w) / 2
    y0 = CARD_H - 6.0 - band_h  # band sits 6 mm above the bottom edge
    dot = pitch * fill
    inset = (pitch - dot) / 2

    els = [text_outline(logo, LOGO_FONT, 5.2, CARD_W / 2, 16.0),
           text_outline(caption, CAPTION_FONT, 1.8, CARD_W / 2, y0 - gap - fid - 1.6)]
    fx = [x0 - gap - fid, x0 + band_w + gap]
    fy = [y0 - gap - fid, y0 + band_h + gap]
    for j, yy in enumerate(fy):
        for i, xx in enumerate(fx):
            if i == 0 and j == 0:  # orientation mark: ring + center dot
                r = fid / 2
                els.append(_circle(xx + r, yy + r, r) + _circle(xx + r, yy + r, r - 0.25, ccw=True)
                           + _circle(xx + r, yy + r, 0.3))
            else:
                els.append(_sq(xx, yy, fid))
    for y, row in enumerate(grid):
        d = "".join(_sq(x0 + x * pitch + inset, y0 + y * pitch + inset, dot)
                    for x, v in enumerate(row) if v)
        if d:
            els.append(d)
    return els


def svg_card(els):
    body = "\n".join(f'    <path fill="#000" d="{d}"/>' for d in els)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_W}mm" height="{CARD_H}mm"
     viewBox="0 0 {CARD_W} {CARD_H}">
  <!-- card outline: alignment only, set this layer to not output -->
  <g id="card-outline">
    <rect x="0" y="0" width="{CARD_W}" height="{CARD_H}" rx="3.2"
          fill="none" stroke="#ff0000" stroke-width="0.1"/>
  </g>
  <!-- everything black below is burned (coating removed) -->
  <g id="burn">
{body}
  </g>
</svg>
"""


def cmd_encode(args):
    src = Path(args.input)
    raw, payload = build_payload(src)
    coded, nblocks = rs_interleave(payload)
    bits = [(byte >> (7 - k)) & 1 for byte in coded for k in range(8)]
    bits = whiten(bits)
    max_cols = int((CARD_W - 2 * 8.0) / args.pitch)  # leave room for fiducials + margin
    cols, rows = layout(len(bits), max_cols)
    grid = make_grid(bits, cols, rows)
    caption = args.caption or f"{src.name}  {len(raw)} B"
    els = card_elements(grid, args.pitch, args.fill, args.logo, caption)
    out = Path(args.output or src.with_suffix(".punchcard.svg").name)
    out.write_text(svg_card(els))
    # xTool Creative Space job with the laser settings baked in (F1 Ultra, blue source)
    from testcard_xcs import write_xcs
    xcs = out.with_suffix(".xcs")
    write_xcs([(d, args.power, args.speed, args.density) for d in els], xcs,
              f"punchcard {src.name}", args.thickness)

    cap_bits = (cols - 2) * (rows - 2)
    print(f"input      {src.name}: {len(raw)} B")
    print(f"payload    {len(payload)} B (header + gzip)")
    print(f"rs coded   {len(coded)} B in {nblocks} blocks of {RS_N}/{RS_K}, "
          f"fixes up to {RS_NSYM // 2 * nblocks} bad bytes spread across blocks")
    print(f"grid       {cols} x {rows} cells, {cap_bits} data cells, {len(bits)} used")
    print(f"band       {cols * args.pitch:.1f} x {rows * args.pitch:.1f} mm at {args.pitch} mm pitch,"
          f" dot {args.pitch * args.fill:.3f} mm")
    print(f"burned     {sum(map(sum, grid))} dots")
    print(f"laser      blue {args.power}% {args.speed} mm/s {args.density} lines/cm, 1 pass,"
          f" card {args.thickness} mm")
    print(f"wrote      {out}, {xcs}")


# ---------------------------------------------------------------- decode


class DecodeError(Exception):
    pass


def _runs(mask):
    """Start (inclusive) and end (exclusive) indexes of True runs in a 1-D array."""
    m = np.concatenate([[0], mask.astype(np.int8), [0]])
    d = np.diff(m)
    return np.where(d == 1)[0], np.where(d == -1)[0]


def _binarize(gray, sigma):
    """Remove slow lighting changes (glare, vignetting), then Otsu. Marks are bright."""
    f = gray.astype(np.float32)
    norm = f - cv2.GaussianBlur(f, (0, 0), sigma)
    norm = cv2.normalize(norm, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    _, b = cv2.threshold(norm, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return b


def _dot_size(binary):
    """Most common horizontal run length of marked pixels, ~ one dot."""
    lengths = []
    for row in binary[::3]:
        s, e = _runs(row)
        lengths.append(e - s)
    lengths = np.concatenate(lengths)
    lengths = lengths[(lengths >= 3) & (lengths <= 60)]  # 1-2 px runs are sensor noise
    if lengths.size == 0:
        raise DecodeError("no marks found")
    hist = np.bincount(lengths)
    return float((hist * np.arange(len(hist))).argmax())  # weight by length so noise can't win


def _find_fiducials(binary, s):
    """Locate the data band, then the four fiducial blobs just outside its corners."""
    k = max(3, int(2.5 * s) | 1)
    closed = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)
    band, best = None, 0
    for i in range(1, n):
        area = stats[i, cv2.CC_STAT_AREA]
        if area < 400 * s * s or area <= best:
            continue
        density = binary[labels == i].mean()  # band ~0.3-0.6, solid regions ~1
        if 0.15 < density < 0.8:
            band, best = i, area
    if band is None:
        raise DecodeError("data band not found")
    band_mask = (labels == band)
    contours, _ = cv2.findContours(band_mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    hull = cv2.convexHull(max(contours, key=cv2.contourArea)).reshape(-1, 2).astype(np.float32)
    # under perspective the band is a trapezoid: snap each bounding-box corner to the hull
    box = cv2.boxPoints(cv2.minAreaRect(hull))
    corners = [hull[np.hypot(*(hull - c).T).argmin()] for c in box]

    k2 = max(3, int(0.8 * s) | 1)
    small = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, np.ones((k2, k2), np.uint8))
    n, labels, stats, cents = cv2.connectedComponentsWithStats(small, connectivity=8)
    cand = []
    for i in range(1, n):
        area = stats[i, cv2.CC_STAT_AREA]
        cx, cy = cents[i]
        if not (15 * s * s < area < 300 * s * s):
            continue
        if band_mask[int(round(cy)), int(round(cx))]:
            continue
        cand.append((cx, cy))
    if len(cand) < 4:
        raise DecodeError(f"found {len(cand)} fiducial candidates, need 4")
    cand = np.array(cand)
    fids = []
    for c in corners:
        dist = np.hypot(*(cand - c).T)
        j = int(dist.argmin())
        if dist[j] > 25 * s:
            raise DecodeError("fiducial missing near a band corner")
        fids.append(cand[j])
    fids = np.array(fids, np.float32)
    if len({tuple(f) for f in fids}) != 4:
        raise DecodeError("fiducials not distinct")
    return fids


def _rectify(gray, fids, s):
    """Warp so fiducials sit on the corners of an upright rectangle, ~10 px per cell."""
    c = fids.mean(axis=0)
    order = np.argsort(np.arctan2(fids[:, 1] - c[1], fids[:, 0] - c[0]))  # clockwise on screen
    p = fids[order]
    d = [np.hypot(*(p[(i + 1) % 4] - p[i])) for i in range(4)]
    if d[0] < d[1]:  # make p0->p1 a long side
        p = np.roll(p, -1, axis=0)
        d = d[1:] + d[:1]
    scale = 10.0 / s
    w = int(max(d[0], d[2]) * scale)
    h = int(max(d[1], d[3]) * scale)
    dst = np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32)
    m = cv2.getPerspectiveTransform(p, dst)
    return cv2.warpPerspective(gray, m, (w, h), flags=cv2.INTER_CUBIC)


def _grid_axes(rect):
    """Find cell centers from the L finder and timing tracks. Returns xc, yc or None if upside down."""
    h, w = rect.shape
    b = _binarize(rect, sigma=w / 8)
    xprof = b[int(h * 0.35):int(h * 0.65)].mean(axis=0)
    yprof = b[:, int(w * 0.35):int(w * 0.65)].mean(axis=1)
    xs, = np.nonzero(xprof > 0.15)
    ys, = np.nonzero(yprof > 0.15)
    if xs.size == 0 or ys.size == 0:
        raise DecodeError("grid edges not found")
    x0, x1, y0, y1 = xs[0], xs[-1], ys[0], ys[-1]
    # cell pitch: the gaps between dot columns make the x profile periodic
    seg = xprof[x0:x1 + 1] - xprof[x0:x1 + 1].mean()
    ac = np.correlate(seg, seg, "full")[len(seg) - 1:]
    p = 6 + int(ac[6:26].argmax())  # rectify targets ~10-14 px per cell
    e = max(1, int(p * 0.7))  # width of one edge cell's dot
    left, right = xprof[x0:x0 + e].mean(), xprof[x1 - e + 1:x1 + 1].mean()
    top, bottom = yprof[y0:y0 + e].mean(), yprof[y1 - e + 1:y1 + 1].mean()
    if left < right and bottom < top:
        return None  # rotated 180
    if not (left > right and bottom > top):
        raise DecodeError("finder pattern not recognized (mirrored or cropped?)")

    f = rect.astype(np.float32)
    hw = max(1, p // 4)
    # top timing row: centers of on cells at even x
    ty = int(y0 + e / 2)
    tx = x0 + _track_peaks(f[ty - hw:ty + hw + 1, x0:x1 + 1].mean(axis=0), p)
    # right timing column: centers of on cells at even y
    rx = int(x1 - e / 2)
    ty_ = y0 + _track_peaks(f[y0:y1 + 1, rx - hw:rx + hw + 1].mean(axis=1), p)
    return _fill_odd(tx), _fill_odd(ty_)


def _track_peaks(prof, pitch):
    """Centers of the on cells in an alternating timing track.

    Uses local maxima of the smoothed profile rather than a threshold, so dots
    that bleed into each other still count separately.
    """
    prof = cv2.GaussianBlur(prof.reshape(1, -1), (0, 0), max(0.5, pitch / 6)).ravel()
    period = 2 * pitch  # one on + one off cell
    half = max(1, int(period * 0.45))
    peaks = []
    for i in range(len(prof)):
        a, b = max(0, i - half), min(len(prof), i + half + 1)
        if prof[i] == prof[a:b].max() and (not peaks or i - peaks[-1] > half):
            peaks.append(i)
    # sub-pixel refine with a parabola through each peak
    out = []
    for i in peaks:
        if 0 < i < len(prof) - 1:
            l, c, r = prof[i - 1], prof[i], prof[i + 1]
            den = l - 2 * c + r
            out.append(i + (0.5 * (l - r) / den if den else 0))
        else:
            out.append(float(i))
    return _fit_track(np.array(out))


def _fit_track(peaks):
    """Index each peak, drop outliers (scratches, dust), and fit a smooth curve.

    The first and last peaks are the corner dots, so they set the count.
    Missing peaks in between are filled from the fit.
    """
    if len(peaks) < 4:
        raise DecodeError("timing track too short")
    step = float(np.median(np.diff(peaks)))
    n = np.concatenate([[0], np.cumsum(np.maximum(0, np.round(np.diff(peaks) / step)))])
    keep = np.ones(len(peaks), bool)
    for _ in range(3):
        coef = np.polyfit(n[keep], peaks[keep], 2)
        keep = np.abs(peaks - np.polyval(coef, n)) < 0.25 * step
    return np.polyval(coef, np.arange(int(n[-1]) + 1))


def _fill_odd(even):
    """Even-index cell centers -> all cell centers (odd ones are midpoints)."""
    full = np.empty(2 * len(even) - 1)
    full[0::2] = even
    full[1::2] = (even[:-1] + even[1:]) / 2
    return full


def _sample(rect, xc, yc):
    pitch = (xc[-1] - xc[0]) / (len(xc) - 1)
    r = max(1, int(pitch * 0.25))
    f = cv2.blur(rect.astype(np.float32), (2 * r + 1, 2 * r + 1))
    xi = np.clip(np.round(xc).astype(int), 0, rect.shape[1] - 1)
    yi = np.clip(np.round(yc).astype(int), 0, rect.shape[0] - 1)
    v = f[np.ix_(yi, xi)]
    inner = v[1:-1, 1:-1]
    thresh = cv2.blur(inner, (15, 15), borderType=cv2.BORDER_REFLECT)  # data is whitened, ~50% on
    return (inner > thresh).astype(np.uint8), pitch


def _unpack(bits):
    bits = whiten(bits.ravel().tolist())
    nbytes = len(bits) // 8
    data = bytes(int("".join(map(str, bits[i * 8:i * 8 + 8])), 2) for i in range(nbytes))
    nblocks = nbytes // RS_N
    if nblocks == 0:
        raise DecodeError("grid too small")
    rsc = RSCodec(RS_NSYM, nsize=RS_N)
    out, fixed = bytearray(), 0
    for blk in range(nblocks):
        block = bytearray(data[i * nblocks + blk] for i in range(RS_N))
        try:
            msg, _, errs = rsc.decode(block)
        except Exception as ex:
            raise DecodeError(f"RS block {blk} unrecoverable: {ex}")
        out += msg
        fixed += len(errs)
    if out[:2] != MAGIC or out[2] != VERSION:
        raise DecodeError("bad header after error correction")
    nlen = out[3]
    name = out[4:4 + nlen].decode(errors="replace")
    gzlen, crc = struct.unpack("<II", out[4 + nlen:12 + nlen])
    raw = gzip.decompress(bytes(out[12 + nlen:12 + nlen + gzlen]))
    if zlib.crc32(raw) != crc:
        raise DecodeError("CRC mismatch")
    return name, raw, fixed, nblocks


def decode_image(path, debug=None):
    gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if gray is None:
        raise DecodeError(f"cannot read {path}")
    errors = []
    for label, g in (("bright marks", gray), ("dark marks", 255 - gray)):
        try:
            b = _binarize(g, sigma=max(g.shape) / 40)
            s = _dot_size(b)
            fids = _find_fiducials(b, s)
            rect = _rectify(g, fids, s)
            axes = _grid_axes(rect)
            if axes is None:
                rect = cv2.rotate(rect, cv2.ROTATE_180)
                axes = _grid_axes(rect)
                if axes is None:
                    raise DecodeError("orientation unresolved")
            xc, yc = axes
            bits, pitch = _sample(rect, xc, yc)
            if debug:
                dbg = cv2.cvtColor(rect, cv2.COLOR_GRAY2BGR)
                for y in yc:
                    for x in xc:
                        cv2.circle(dbg, (int(x), int(y)), 1, (0, 0, 255), -1)
                cv2.imwrite(str(debug), dbg)
            name, raw, fixed, nblocks = _unpack(bits)
            return dict(name=name, raw=raw, fixed=fixed, nblocks=nblocks, polarity=label,
                        cols=len(xc), rows=len(yc), pitch_px=pitch / 10 * s)
        except DecodeError as ex:
            errors.append(f"{label}: {ex}")
    raise DecodeError("; ".join(errors))


def cmd_decode(args):
    try:
        r = decode_image(args.image, args.debug)
    except DecodeError as ex:
        print(f"decode failed: {ex}", file=sys.stderr)
        return 1
    out = Path(args.output or r["name"])
    out.write_bytes(r["raw"])
    print(f"grid       {r['cols']} x {r['rows']} cells ({r['polarity']}), ~{r['pitch_px']:.1f} px per cell")
    print(f"corrected  {r['fixed']} bytes across {r['nblocks']} RS blocks")
    print(f"wrote      {out} ({len(r['raw'])} B, CRC ok)")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("encode", help="file -> card SVG")
    e.add_argument("input")
    e.add_argument("-o", "--output")
    e.add_argument("--pitch", type=float, default=0.25,
                   help="cell pitch in mm (default 0.25, the smallest that stayed sharp on the test card)")
    e.add_argument("--power", type=int, default=80, help="blue laser power %% (default 80)")
    e.add_argument("--speed", type=int, default=1600, help="mm/s (default 1600)")
    e.add_argument("--density", type=int, default=200, help="fill lines/cm (default 200)")
    e.add_argument("--thickness", type=float, default=0.2, help="card thickness mm (default 0.2)")
    e.add_argument("--fill", type=float, default=0.80,
                   help="dot size as a fraction of pitch, leaves room for laser bleed (default 0.80)")
    e.add_argument("--logo", default="laser-card")
    e.add_argument("--caption")
    e.set_defaults(func=cmd_encode)
    d = sub.add_parser("decode", help="photo -> file")
    d.add_argument("image")
    d.add_argument("-o", "--output", help="output path (default: original filename)")
    d.add_argument("--debug", help="write the rectified image with sample points to this path")
    d.set_defaults(func=cmd_decode)
    args = p.parse_args()
    if args.cmd == "decode" and cv2 is None:
        p.error("decode needs numpy and opencv-python-headless")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
