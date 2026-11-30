# SPDX-FileCopyrightText: 2026 Mikey Sklar
# SPDX-License-Identifier: MIT
"""Card v2: a file on a black metal business card, six tiles, fiber laser.

The layout is the fiber dot-size strip that read with zero errors: six tiles,
each 99 x 75 cells at 0.20 mm pitch with 0.070 mm dots and its own four corner
fiducials, so the decoder lines up each tile on its own and a slightly bent
card or lens distortion does not matter.

Data path: file -> gzip -> header -> Reed-Solomon blocks, byte-interleaved ->
whitened bits -> tiles in order (left to right, top to bottom, row-major in
each tile). Error correction fills the card: the encoder uses every spare
byte as RS parity. The first 48 cells of every tile repeat a 16-bit format
word (parity bytes per block, block count) three times; the decoder takes a
bitwise majority over all 18 copies. Upright vs upside down is settled by
which way the data decodes.

  python card2.py encode file.ino [-o out]   # out.svg + out.xcs (fiber 70% 2000 mm/s)
  python card2.py decode photo.jpg [-o file]
"""

import argparse
import sys
from pathlib import Path

import dotsize_strip as ds
import punchcard as pc

PITCH, DOT = 0.20, 0.070  # mm, from the fiber strip: 0.0% bit errors, 87% gap open
COLS, ROWS = 99, 75  # per tile, odd like every grid here
COL_CX = [15.2, 42.8, 70.4]
ROW_CY = [12.4, 38.4]
FMT_BITS, FMT_COPIES = 16, 3
POWER, SPEED, DENSITY = 70, 2000, 200
URL = "github.com/mikeysklar/laser-card"


def tiles():
    """[(x0, y0, pitch, cols, rows)] in card mm, reading order."""
    return [(cx - COLS * PITCH / 2, cy - ROWS * PITCH / 2, PITCH, COLS, ROWS)
            for cy in ROW_CY for cx in COL_CX]


TILE_CELLS = (COLS - 2) * (ROWS - 2)
DATA_CELLS = TILE_CELLS - FMT_BITS * FMT_COPIES
CAP_BYTES = len(tiles()) * DATA_CELLS // 8
NBLOCKS = CAP_BYTES // pc.RS_N


def fmt_word(nsym, nblocks):
    w = (nsym << 8) | nblocks
    return [(w >> (FMT_BITS - 1 - i)) & 1 for i in range(FMT_BITS)]


def tile_bits(nsym, nblocks, stream):
    """Split the whitened stream into per-tile bit lists, each led by the format copies."""
    fmt = fmt_word(nsym, nblocks) * FMT_COPIES
    out = []
    for t in range(len(tiles())):
        out.append(fmt + list(stream[t * DATA_CELLS:(t + 1) * DATA_CELLS]))
    return out


def encode_bits(payload):
    """payload bytes -> (nsym, per-tile bits). RS parity grows to fill the card."""
    k = -(-len(payload) // NBLOCKS)
    nsym = pc.RS_N - k
    if nsym < 16:
        raise SystemExit(f"payload {len(payload)} B is too big for this card")
    padded = payload + bytes(NBLOCKS * k - len(payload))
    rsc = pc.RSCodec(nsym, nsize=pc.RS_N)
    blocks = [bytes(rsc.encode(padded[i * k:(i + 1) * k])) for i in range(NBLOCKS)]
    coded = bytes(blocks[b][i] for i in range(pc.RS_N) for b in range(NBLOCKS))
    bits = [(byte >> (7 - j)) & 1 for byte in coded for j in range(8)]
    bits += [0] * (len(tiles()) * DATA_CELLS - len(bits))
    return nsym, tile_bits(nsym, NBLOCKS, pc.whiten(bits))


def card_elements(tbits, title, caption):
    f, g = ds.FID, ds.GAP
    inset = (PITCH - DOT) / 2
    els = []
    for (x0, y0, pitch, cols, rows), bits in zip(tiles(), tbits):
        w, h = cols * pitch, rows * pitch
        els += [pc._sq(xx, yy, f) for xx in (x0 - g - f, x0 + w + g) for yy in (y0 - g - f, y0 + h + g)]
        for y, row in enumerate(pc.make_grid(bits, cols, rows)):
            d = "".join(pc._sq(x0 + x * pitch + inset, y0 + y * pitch + inset, DOT)
                        for x, v in enumerate(row) if v)
            if d:
                els.append(d)
    mid = (ROW_CY[0] + ROW_CY[1]) / 2
    els.append(pc.text_outline(title, pc.LOGO_FONT, 2.0, pc.CARD_W / 2, mid + 0.7))
    els.append(pc.text_outline(caption, pc.LOGO_FONT, 1.4, pc.CARD_W / 2,
                               ROW_CY[1] + ROWS * PITCH / 2 + g + f + 2.2))
    return els


def cmd_encode(args):
    src = Path(args.input)
    raw, payload = pc.build_payload(src)
    nsym, tbits = encode_bits(payload)
    title = args.title or f"{src.name}  {len(raw)} B"
    els = card_elements(tbits, title, args.caption)
    # default name matches *.punchcard.* in .gitignore: a card carries its source file
    base = args.output or src.stem + ".v2.punchcard"
    svg, xcs = Path(base + ".svg"), Path(base + ".xcs")
    svg.write_text(pc.svg_card(els))
    from testcard_xcs import write_xcs
    write_xcs([(d, POWER, SPEED, DENSITY) for d in els], xcs,
              f"card v2 {src.name}", args.thickness, source="red")
    k = pc.RS_N - nsym
    print(f"input      {src.name}: {len(raw)} B, payload {len(payload)} B (header + gzip)")
    print(f"rs coded   {NBLOCKS} blocks of {pc.RS_N}/{k}, each fixes {nsym // 2} bad bytes "
          f"({nsym // 2 / pc.RS_N:.0%})")
    print(f"tiles      6 x {COLS} x {ROWS} cells at {PITCH} mm, dot {DOT} mm, "
          f"{len(payload) / (NBLOCKS * k):.0%} of data space used")
    print(f"laser      fiber {POWER}% {SPEED} mm/s {DENSITY} lines/cm, card {args.thickness} mm")
    print(f"wrote      {svg}, {xcs}")


# ---------------------------------------------------------------- decode


def _unpack(tile_samples):
    """Per-tile bit arrays (interior, row-major) -> (name, raw, fixed, nsym)."""
    np = pc.np
    flat = [t.ravel() for t in tile_samples]
    copies = np.array([f[i * FMT_BITS:(i + 1) * FMT_BITS] for f in flat for i in range(FMT_COPIES)])
    word = int("".join(str(int(b)) for b in (copies.mean(0) > 0.5).astype(int)), 2)
    nsym, nblocks = word >> 8, word & 0xFF
    if nblocks != NBLOCKS or not 16 <= nsym < pc.RS_N:
        raise pc.DecodeError(f"bad format word nsym={nsym} nblocks={nblocks}")
    stream = np.concatenate([f[FMT_BITS * FMT_COPIES:] for f in flat]).tolist()
    bits = pc.whiten(stream)[:NBLOCKS * pc.RS_N * 8]
    data = np.packbits(np.frombuffer(bytes(bits), np.uint8)).tobytes()
    rsc = pc.RSCodec(nsym, nsize=pc.RS_N)
    out, fixed = bytearray(), 0
    for blk in range(NBLOCKS):
        block = bytearray(data[i * NBLOCKS + blk] for i in range(pc.RS_N))
        try:
            msg, _, errs = rsc.decode(block)
        except Exception as ex:
            raise pc.DecodeError(f"RS block {blk} unrecoverable: {ex}")
        out += msg
        fixed += len(errs)
    import gzip
    import struct
    import zlib
    if out[:2] != pc.MAGIC or out[2] != pc.VERSION:
        raise pc.DecodeError("bad header after error correction")
    nlen = out[3]
    name = out[4:4 + nlen].decode(errors="replace")
    gzlen, crc = struct.unpack("<II", out[4 + nlen:12 + nlen])
    raw = gzip.decompress(bytes(out[12 + nlen:12 + nlen + gzlen]))
    if zlib.crc32(raw) != crc:
        raise pc.DecodeError("CRC mismatch")
    return name, raw, fixed, nsym


def decode_image(path):
    cv2 = pc.cv2
    gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if gray is None:
        raise pc.DecodeError(f"cannot read {path}")
    g = tiles()
    errors = []
    for label, im in (("bright marks", gray), ("dark marks", 255 - gray)):
        try:
            blobs = ds._fid_blobs(im)
            hs = ds._fit(blobs, g)
        except SystemExit as ex:
            errors.append(f"{label}: {ex}")
            continue
        for n, h in enumerate(hs):
            res = [ds._sample_patch(im, h, k, g, blobs) for k in range(len(g))]
            try:
                name, raw, fixed, nsym = _unpack([bits for _, bits, _ in res])
            except pc.DecodeError as ex:
                errors.append(f"{label}, fit {n}: {ex}")
                continue
            return dict(name=name, raw=raw, fixed=fixed, nsym=nsym, polarity=label,
                        fids=len(blobs), cell_px=sum(c for _, _, c in res) / len(res))
    raise pc.DecodeError("; ".join(errors))


def cmd_decode(args):
    try:
        r = decode_image(args.image)
    except pc.DecodeError as ex:
        print(f"decode failed: {ex}", file=sys.stderr)
        return 1
    out = Path(args.output or r["name"])
    out.write_bytes(r["raw"])
    cap = r["nsym"] // 2 * NBLOCKS
    print(f"found      {r['fids']} fiducials ({r['polarity']}), ~{r['cell_px']:.1f} px per cell")
    print(f"corrected  {r['fixed']} bytes across {NBLOCKS} RS blocks (could fix up to {cap})")
    print(f"wrote      {out} ({len(r['raw'])} B, CRC ok)")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("encode")
    e.add_argument("input")
    e.add_argument("-o", "--output", help="output name without suffix")
    e.add_argument("--title", help="line between the tile rows (default: file name and size)")
    e.add_argument("--caption", default=URL, help="line under the bottom tiles")
    e.add_argument("--thickness", type=float, default=0.2)
    e.set_defaults(func=cmd_encode)
    d = sub.add_parser("decode")
    d.add_argument("image")
    d.add_argument("-o", "--output", help="output file (default: name stored on the card)")
    d.set_defaults(func=cmd_decode)
    a = ap.parse_args()
    sys.exit(a.func(a))


if __name__ == "__main__":
    main()
