// SPDX-FileCopyrightText: 2026 Mikey Sklar
// SPDX-License-Identifier: MIT
//
// Card v2 decoder in plain JavaScript, a port of `card2.py decode`.
// gray (Uint8Array, w x h) -> fiducials -> per-tile homography -> cell bits
// -> format word -> unwhiten -> de-interleave -> Reed-Solomon -> gunzip -> CRC.

import { rsDecode } from "./rs.js";

// ---- card v2 layout (must match card2.py) --------------------------------
const PITCH = 0.2, COLS = 99, ROWS = 75;
const COL_CX = [15.2, 42.8, 70.4], ROW_CY = [12.4, 38.4];
const FID = 1.6, GAP = 0.8;
const FMT_BITS = 16, FMT_COPIES = 3;
const RS_N = 255;
const TILES = ROW_CY.flatMap((cy) => COL_CX.map((cx) =>
  ({ x0: cx - (COLS * PITCH) / 2, y0: cy - (ROWS * PITCH) / 2 })));
const TILE_CELLS = (COLS - 2) * (ROWS - 2);
const DATA_CELLS = TILE_CELLS - FMT_BITS * FMT_COPIES;
const NBLOCKS = Math.floor(Math.floor((TILES.length * DATA_CELLS) / 8) / RS_N);

export class DecodeError extends Error {}

// ---- small image helpers --------------------------------------------------

/** Separable box blur with clamped edges, radius r, Float32 in and out. */
function boxBlur(src, w, h, r) {
  const tmp = new Float32Array(w * h), out = new Float32Array(w * h);
  const n = 2 * r + 1;
  for (let y = 0; y < h; y++) {
    const row = y * w;
    let s = 0;
    for (let i = -r; i <= r; i++) s += src[row + Math.min(w - 1, Math.max(0, i))];
    for (let x = 0; x < w; x++) {
      tmp[row + x] = s / n;
      s += src[row + Math.min(w - 1, x + r + 1)] - src[row + Math.max(0, x - r)];
    }
  }
  for (let x = 0; x < w; x++) {
    let s = 0;
    for (let i = -r; i <= r; i++) s += tmp[Math.min(h - 1, Math.max(0, i)) * w + x];
    for (let y = 0; y < h; y++) {
      out[y * w + x] = s / n;
      s += tmp[Math.min(h - 1, y + r + 1) * w + x] - tmp[Math.max(0, y - r) * w + x];
    }
  }
  return out;
}

/** Gaussian blur approximated by three box blurs. */
function gaussBlur(src, w, h, sigma) {
  const r = Math.max(1, Math.round((Math.sqrt(4 * sigma * sigma + 1) - 1) / 2));
  let a = Float32Array.from(src);
  for (let i = 0; i < 3; i++) a = boxBlur(a, w, h, r);
  return a;
}

/** Remove slow lighting changes, then Otsu. Marks are bright. Returns Uint8Array of 0/1. */
function binarize(gray, w, h, sigma) {
  const bg = gaussBlur(gray, w, h, sigma);
  const norm = new Float32Array(w * h);
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < norm.length; i++) {
    const v = gray[i] - bg[i];
    norm[i] = v;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  const q = new Uint8Array(w * h), hist = new Float64Array(256);
  const k = hi > lo ? 255 / (hi - lo) : 0;
  for (let i = 0; i < q.length; i++) { q[i] = Math.floor((norm[i] - lo) * k); hist[q[i]]++; }
  // Otsu
  let sum = 0, total = q.length;
  for (let t = 0; t < 256; t++) sum += t * hist[t];
  let sumB = 0, wB = 0, best = -1, thresh = 0;
  for (let t = 0; t < 256; t++) {
    wB += hist[t];
    if (wB === 0) continue;
    const wF = total - wB;
    if (wF === 0) break;
    sumB += t * hist[t];
    const mB = sumB / wB, mF = (sum - sumB) / wF;
    const between = wB * wF * (mB - mF) * (mB - mF);
    if (between > best) { best = between; thresh = t; }
  }
  const b = new Uint8Array(w * h);
  for (let i = 0; i < b.length; i++) b[i] = q[i] > thresh ? 1 : 0;
  return b;
}

/** 8-connected components. Returns labels (Int32Array, 0 = background) and stats per label. */
function components(b, w, h) {
  const labels = new Int32Array(w * h);
  const parent = [0];
  const find = (x) => { while (parent[x] !== x) { parent[x] = parent[parent[x]]; x = parent[x]; } return x; };
  const union = (a, c) => { a = find(a); c = find(c); if (a !== c) parent[Math.max(a, c)] = Math.min(a, c); };
  let next = 1;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      if (!b[i]) continue;
      let l = 0;
      const nb = [];
      if (x > 0 && labels[i - 1]) nb.push(labels[i - 1]);
      if (y > 0) {
        const up = i - w;
        if (x > 0 && labels[up - 1]) nb.push(labels[up - 1]);
        if (labels[up]) nb.push(labels[up]);
        if (x < w - 1 && labels[up + 1]) nb.push(labels[up + 1]);
      }
      if (nb.length === 0) { l = next++; parent.push(l); }
      else { l = nb[0]; for (let j = 1; j < nb.length; j++) { union(l, nb[j]); } l = find(l); }
      labels[i] = l;
    }
  }
  // flatten and collect stats
  const remap = new Int32Array(next);
  let n = 0;
  for (let l = 1; l < next; l++) { const r = find(l); remap[l] = r === l ? ++n : 0; }
  for (let l = 1; l < next; l++) remap[l] = remap[find(l)];
  const st = Array.from({ length: n + 1 }, () =>
    ({ minx: Infinity, miny: Infinity, maxx: -1, maxy: -1, area: 0, sx: 0, sy: 0 }));
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      if (!labels[i]) continue;
      const l = (labels[i] = remap[labels[i]]);
      const s = st[l];
      if (x < s.minx) s.minx = x;
      if (x > s.maxx) s.maxx = x;
      if (y < s.miny) s.miny = y;
      if (y > s.maxy) s.maxy = y;
      s.area++; s.sx += x; s.sy += y;
    }
  }
  return { labels, st, n };
}

function convexHull(pts) {
  pts = pts.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (pts.length < 3) return pts;
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower = [], upper = [];
  for (const p of pts) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
    lower.push(p);
  }
  for (let i = pts.length - 1; i >= 0; i--) {
    const p = pts[i];
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop();
    upper.push(p);
  }
  return lower.slice(0, -1).concat(upper.slice(0, -1));
}

/** Minimum-area rotated rectangle: {w, h, corners}. */
function minAreaRect(pts) {
  const hull = convexHull(pts);
  if (hull.length < 3) return { w: 0, h: 0, corners: [] };
  let best = null;
  for (let i = 0; i < hull.length; i++) {
    const a = hull[i], b = hull[(i + 1) % hull.length];
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (len === 0) continue;
    const u = [(b[0] - a[0]) / len, (b[1] - a[1]) / len], v = [-u[1], u[0]];
    let u0 = Infinity, u1 = -Infinity, v0 = Infinity, v1 = -Infinity;
    for (const p of hull) {
      const pu = p[0] * u[0] + p[1] * u[1], pv = p[0] * v[0] + p[1] * v[1];
      if (pu < u0) u0 = pu;
      if (pu > u1) u1 = pu;
      if (pv < v0) v0 = pv;
      if (pv > v1) v1 = pv;
    }
    const area = (u1 - u0) * (v1 - v0);
    if (!best || area < best.area) best = { area, u, v, u0, u1, v0, v1 };
  }
  const { u, v, u0, u1, v0, v1 } = best;
  const pt = (pu, pv) => [u[0] * pu + v[0] * pv, u[1] * pu + v[1] * pv];
  return { w: u1 - u0, h: v1 - v0, corners: [pt(u0, v0), pt(u1, v0), pt(u1, v1), pt(u0, v1)] };
}

// ---- fiducials ------------------------------------------------------------

/** Solid, square-ish bright blobs of a common size: the fiducials. Returns [[x, y], ...]. */
export function findFiducials(gray, w, h) {
  const b = binarize(gray, w, h, Math.max(w, h) / 40);
  const { labels, st, n } = components(b, w, h);
  const cand = [];
  for (let i = 1; i <= n; i++) {
    const s = st[i];
    const bw = s.maxx - s.minx + 1, bh = s.maxy - s.miny + 1, a = s.area;
    if (a < 100 || a > 0.01 * w * h || !(bw / bh > 0.6 && bw / bh < 1.67)) continue;
    // hull of per-row extremes equals hull of all pixels
    const pts = [];
    for (let y = s.miny; y <= s.maxy; y++) {
      let lo = -1, hi = -1;
      for (let x = s.minx; x <= s.maxx; x++) if (labels[y * w + x] === i) { if (lo < 0) lo = x; hi = x; }
      if (lo >= 0) { pts.push([lo, y]); if (hi !== lo) pts.push([hi, y]); }
    }
    const r = minAreaRect(pts);
    if (r.w * r.h === 0 || a / (r.w * r.h) < 0.8 || !(r.w / r.h > 0.75 && r.w / r.h < 1.33)) continue;
    // a fiducial has bare card around it; merged data dots do not
    const m = Math.floor(Math.max(bw, bh) * 0.35);
    const y0 = Math.max(0, s.miny - m), y1 = Math.min(h, s.maxy + 1 + m);
    const x0 = Math.max(0, s.minx - m), x1 = Math.min(w, s.maxx + 1 + m);
    let ring = 0;
    for (let y = y0; y < y1; y++)
      for (let x = x0; x < x1; x++) { const j = y * w + x; if (b[j] && labels[j] !== i) ring++; }
    if (ring / ((y1 - y0) * (x1 - x0)) > 0.05) continue;
    cand.push({ a, c: [s.sx / a, s.sy / a] });
  }
  if (cand.length < 4) throw new DecodeError(`found ${cand.length} fiducial-like blobs, need 16`);
  // the largest blob size shared by at least 12 blobs (within +-35%)
  const areas = cand.map((c) => c.a).sort((p, q) => q - p);
  let a0 = null;
  for (const a of areas) {
    if (cand.filter((c) => c.a > a * 0.65 && c.a < a * 1.35).length >= 12) { a0 = a; break; }
  }
  if (a0 === null) throw new DecodeError("no group of fiducial-sized blobs found");
  return cand.filter((c) => c.a > a0 * 0.65 && c.a < a0 * 1.35).map((c) => c.c);
}

// ---- homography -----------------------------------------------------------

/** Solve A x = b (n x n) by Gaussian elimination with partial pivoting. */
function solve(A, bvec) {
  const n = bvec.length;
  const M = A.map((row, i) => row.concat([bvec[i]]));
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    if (Math.abs(M[p][c]) < 1e-12) throw new DecodeError("degenerate point set");
    [M[c], M[p]] = [M[p], M[c]];
    for (let r = c + 1; r < n; r++) {
      const f = M[r][c] / M[c][c];
      for (let k = c; k <= n; k++) M[r][k] -= f * M[c][k];
    }
  }
  const x = new Array(n).fill(0);
  for (let r = n - 1; r >= 0; r--) {
    let s = M[r][n];
    for (let k = r + 1; k < n; k++) s -= M[r][k] * x[k];
    x[r] = s / M[r][r];
  }
  return x;
}

/** Similarity transform that centers points and scales mean distance to sqrt(2). */
function normalizer(pts) {
  let cx = 0, cy = 0;
  for (const p of pts) { cx += p[0]; cy += p[1]; }
  cx /= pts.length; cy /= pts.length;
  let d = 0;
  for (const p of pts) d += Math.hypot(p[0] - cx, p[1] - cy);
  const s = Math.SQRT2 / (d / pts.length || 1);
  return [s, 0, -s * cx, 0, s, -s * cy, 0, 0, 1];
}

function matMul(A, B) {
  const C = new Array(9).fill(0);
  for (let r = 0; r < 3; r++)
    for (let c = 0; c < 3; c++)
      for (let k = 0; k < 3; k++) C[r * 3 + c] += A[r * 3 + k] * B[k * 3 + c];
  return C;
}

function matInv(m) {
  const [a, b, c, d, e, f, g, h, i] = m;
  const A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g;
  const det = a * A + b * B + c * C;
  return [A / det, -(b * i - c * h) / det, (b * f - c * e) / det,
    B / det, (a * i - c * g) / det, -(a * f - c * d) / det,
    C / det, -(a * h - b * g) / det, (a * e - b * d) / det];
}

export function project(H, p) {
  const z = H[6] * p[0] + H[7] * p[1] + H[8];
  return [(H[0] * p[0] + H[1] * p[1] + H[2]) / z, (H[3] * p[0] + H[4] * p[1] + H[5]) / z];
}

/** Least-squares homography src -> dst (4 or more points), with point normalization. */
function homography(src, dst) {
  const Ts = normalizer(src), Td = normalizer(dst);
  const s = src.map((p) => project(Ts, p)), d = dst.map((p) => project(Td, p));
  const AtA = Array.from({ length: 8 }, () => new Array(8).fill(0));
  const Atb = new Array(8).fill(0);
  const addRow = (row, rhs) => {
    for (let i = 0; i < 8; i++) {
      Atb[i] += row[i] * rhs;
      for (let j = 0; j < 8; j++) AtA[i][j] += row[i] * row[j];
    }
  };
  for (let k = 0; k < s.length; k++) {
    const [x, y] = s[k], [u, v] = d[k];
    addRow([x, y, 1, 0, 0, 0, -u * x, -u * y], u);
    addRow([0, 0, 0, x, y, 1, -v * x, -v * y], v);
  }
  const h = solve(AtA, Atb);
  const Hn = [...h, 1];
  return matMul(matInv(Td), matMul(Hn, Ts));
}

/** Least squares, then drop matches off by more than tol px and refit (stands in for RANSAC). */
function robustHomography(src, dst, tol = 5) {
  let H = homography(src, dst);
  for (let it = 0; it < 2; it++) {
    const keep = src.map((p, i) => { const q = project(H, p); return Math.hypot(q[0] - dst[i][0], q[1] - dst[i][1]) < tol; });
    const s2 = src.filter((_, i) => keep[i]), d2 = dst.filter((_, i) => keep[i]);
    if (s2.length < 4 || s2.length === src.length) break;
    H = homography(s2, d2);
  }
  return H;
}

// ---- layout fit -----------------------------------------------------------

/** Fiducial centers (mm) of the given tiles, per tile in (left, top) (left, bottom) (right, top) (right, bottom) order. */
function fidLayout(tiles) {
  const pts = [];
  for (const t of tiles) {
    for (const xx of [t.x0 - GAP - FID / 2, t.x0 + COLS * PITCH + GAP + FID / 2])
      for (const yy of [t.y0 - GAP - FID / 2, t.y0 + ROWS * PITCH + GAP + FID / 2]) pts.push([xx, yy]);
  }
  return pts;
}

function nearest(blobs, q) {
  let bi = -1, bd = Infinity;
  for (let i = 0; i < blobs.length; i++) {
    const d = Math.hypot(blobs[i][0] - q[0], blobs[i][1] - q[1]);
    if (d < bd) { bd = d; bi = i; }
  }
  return { i: bi, d: bd };
}

/** Candidate homographies card-mm -> photo px, card upright and upside down. */
function fitCard(blobs) {
  const layout = fidLayout(TILES);
  const sIdx = (f) => layout.reduce((bi, p, i) => (f(p, layout[bi]) ? i : bi), 0);
  const outer = [
    layout[sIdx((p, b) => p[0] + p[1] < b[0] + b[1])],
    layout[sIdx((p, b) => p[0] - p[1] > b[0] - b[1])],
    layout[sIdx((p, b) => p[0] + p[1] > b[0] + b[1])],
    layout[sIdx((p, b) => p[0] - p[1] < b[0] - b[1])],
  ];
  // the rotated box around all fiducials stands in for the outer four, clockwise from a long side
  let box = minAreaRect(blobs).corners;
  const cx = box.reduce((s, p) => s + p[0], 0) / 4, cy = box.reduce((s, p) => s + p[1], 0) / 4;
  box.sort((p, q) => Math.atan2(p[1] - cy, p[0] - cx) - Math.atan2(q[1] - cy, q[0] - cx));
  const dist = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1]);
  if (dist(box[0], box[1]) < dist(box[1], box[2])) box = box.slice(1).concat(box.slice(0, 1));
  const fits = [];
  for (const rot of [0, 2]) {
    const img = box.slice(rot).concat(box.slice(0, rot));
    let H = homography(outer, img), n = 0;
    for (let it = 0; it < 3; it++) {
      const proj = layout.map((p) => project(H, p));
      const tol = 0.3 * dist(proj[0], proj[1]);
      const src = [], dst = [];
      layout.forEach((p, k) => {
        const m = nearest(blobs, proj[k]);
        if (m.d < tol) { src.push(p); dst.push(blobs[m.i]); }
      });
      if (src.length < 8) break;
      H = robustHomography(src, dst);
      n = src.length;
    }
    if (n >= 8) fits.push(H);
  }
  if (!fits.length) throw new DecodeError("could not match fiducials to the card layout");
  return fits;
}

/** Refit H to tile k's own four fiducials; fall back to H if one is missing. */
function tileHomography(blobs, H, k) {
  const lay = fidLayout([TILES[k]]);
  const a = project(H, [0, 0]), b = project(H, [FID + GAP, 0]);
  const tol = 0.5 * Math.hypot(b[0] - a[0], b[1] - a[1]);
  const dst = [];
  for (const p of lay) {
    const m = nearest(blobs, project(H, p));
    if (m.d > tol) return H;
    dst.push(blobs[m.i]);
  }
  return homography(lay, dst);
}

// ---- sampling -------------------------------------------------------------

function integral(gray, w, h) {
  const I = new Uint32Array((w + 1) * (h + 1));
  for (let y = 0; y < h; y++) {
    let row = 0;
    for (let x = 0; x < w; x++) {
      row += gray[y * w + x];
      I[(y + 1) * (w + 1) + x + 1] = I[y * (w + 1) + x + 1] + row;
    }
  }
  return I;
}

/** Thresholded bits of tile k's interior cells (row-major), plus cell size in px. */
function sampleTile(gray, I, w, h, H, k) {
  const t = TILES[k];
  const nx = COLS - 2, ny = ROWS - 2;
  const cell = (() => {
    const p = project(H, [t.x0 + 1.5 * PITCH, t.y0 + 1.5 * PITCH]);
    const q = project(H, [t.x0 + 2.5 * PITCH, t.y0 + 1.5 * PITCH]);
    return Math.hypot(q[0] - p[0], q[1] - p[1]);
  })();
  const r = Math.max(1, Math.floor(cell * 0.25));
  const W1 = w + 1;
  const v = new Float32Array(nx * ny);
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const p = project(H, [t.x0 + (i + 1.5) * PITCH, t.y0 + (j + 1.5) * PITCH]);
      const xc = Math.round(p[0]), yc = Math.round(p[1]);
      const x0 = Math.max(0, xc - r), x1 = Math.min(w, xc + r + 1);
      const y0 = Math.max(0, yc - r), y1 = Math.min(h, yc + r + 1);
      const area = (x1 - x0) * (y1 - y0);
      v[j * nx + i] = area > 0
        ? (I[y1 * W1 + x1] - I[y0 * W1 + x1] - I[y1 * W1 + x0] + I[y0 * W1 + x0]) / area : 0;
    }
  }
  // threshold against the local 15 x 15 mean (data is whitened, ~50% marked)
  const refl = (i, n) => (i < 0 ? -i - 1 : i >= n ? 2 * n - i - 1 : i);
  const bits = new Uint8Array(nx * ny);
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      let s = 0;
      for (let dj = -7; dj <= 7; dj++) {
        const jj = refl(j + dj, ny) * nx;
        for (let di = -7; di <= 7; di++) s += v[jj + refl(i + di, nx)];
      }
      bits[j * nx + i] = v[j * nx + i] > s / 225 ? 1 : 0;
    }
  }
  return { bits, cell };
}

// ---- payload --------------------------------------------------------------

function whiten(bits) {
  let lfsr = 0xace1;
  const out = new Uint8Array(bits.length);
  for (let i = 0; i < bits.length; i++) {
    out[i] = bits[i] ^ (lfsr & 1);
    const bit = ((lfsr >> 0) ^ (lfsr >> 2) ^ (lfsr >> 3) ^ (lfsr >> 5)) & 1;
    lfsr = (lfsr >> 1) | (bit << 15);
  }
  return out;
}

const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

export function crc32(bytes) {
  let c = 0xffffffff;
  for (const b of bytes) c = CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

async function gunzip(bytes) {
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

/** Per-tile bit arrays -> {name, data, fixed, nsym}. */
async function unpack(tileBits) {
  const copies = [];
  for (const b of tileBits)
    for (let c = 0; c < FMT_COPIES; c++) copies.push(b.subarray(c * FMT_BITS, (c + 1) * FMT_BITS));
  let word = 0;
  for (let i = 0; i < FMT_BITS; i++) {
    const ones = copies.reduce((s, c) => s + c[i], 0);
    word = (word << 1) | (ones / copies.length > 0.5 ? 1 : 0);
  }
  const nsym = word >> 8, nblocks = word & 0xff;
  if (nblocks !== NBLOCKS || nsym < 16 || nsym >= RS_N)
    throw new DecodeError(`bad format word nsym=${nsym} nblocks=${nblocks}`);

  const stream = new Uint8Array(tileBits.length * DATA_CELLS);
  tileBits.forEach((b, t) => stream.set(b.subarray(FMT_BITS * FMT_COPIES), t * DATA_CELLS));
  const bits = whiten(stream);
  const data = new Uint8Array(NBLOCKS * RS_N);
  for (let i = 0; i < data.length; i++) {
    let v = 0;
    for (let k = 0; k < 8; k++) v = (v << 1) | bits[i * 8 + k];
    data[i] = v;
  }
  const out = [];
  let fixed = 0;
  for (let blk = 0; blk < NBLOCKS; blk++) {
    const cw = new Array(RS_N);
    for (let i = 0; i < RS_N; i++) cw[i] = data[i * NBLOCKS + blk];
    let r;
    try { r = rsDecode(cw, nsym); } catch (e) { throw new DecodeError(`RS block ${blk} unrecoverable: ${e.message}`); }
    out.push(...r.msg);
    fixed += r.fixed;
  }
  const msg = Uint8Array.from(out);
  if (msg[0] !== 0x50 || msg[1] !== 0x43 || msg[2] !== 1) throw new DecodeError("bad header after error correction");
  const nlen = msg[3];
  const name = new TextDecoder().decode(msg.subarray(4, 4 + nlen));
  const dv = new DataView(msg.buffer, 4 + nlen, 8);
  const gzlen = dv.getUint32(0, true), crc = dv.getUint32(4, true);
  const raw = await gunzip(msg.subarray(12 + nlen, 12 + nlen + gzlen));
  if (crc32(raw) !== crc) throw new DecodeError("CRC mismatch");
  return { name, data: raw, fixed, nsym };
}

// ---- top level ------------------------------------------------------------

/**
 * Decode a card from a grayscale image. log(msg) gets progress lines.
 * Returns {name, data, fixed, capacity, polarity, fiducials, cellPx}.
 */
export async function decodeGray(gray, w, h, log = () => {}) {
  const errors = [];
  for (const [label, img] of [["bright marks", gray], ["dark marks", null]]) {
    const g = img || gray.map((v) => 255 - v);
    let blobs, fits;
    try {
      blobs = findFiducials(g, w, h);
      fits = fitCard(blobs);
    } catch (e) {
      if (!(e instanceof DecodeError)) throw e;
      errors.push(`${label}: ${e.message}`);
      continue;
    }
    log(`found ${blobs.length} fiducials (${label})`);
    const I = integral(g, w, h);
    for (let n = 0; n < fits.length; n++) {
      const res = TILES.map((_, k) => sampleTile(g, I, w, h, tileHomography(blobs, fits[n], k), k));
      try {
        const r = await unpack(res.map((x) => x.bits));
        return {
          ...r, capacity: Math.floor(r.nsym / 2) * NBLOCKS, polarity: label, fiducials: blobs.length,
          cellPx: res.reduce((s, x) => s + x.cell, 0) / res.length,
        };
      } catch (e) {
        if (!(e instanceof DecodeError)) throw e;
        errors.push(`${label}, fit ${n}: ${e.message}`);
      }
    }
  }
  throw new DecodeError(errors.join("; "));
}
