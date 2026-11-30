// SPDX-FileCopyrightText: 2026 Mikey Sklar
// SPDX-License-Identifier: MIT
//
// Reed-Solomon decoder over GF(256), compatible with Python reedsolo's defaults
// (primitive polynomial 0x11d, generator 2, first consecutive root 0).
// Berlekamp-Massey, Chien search and Forney, after the Wikiversity
// "Reed-Solomon codes for coders" article that reedsolo is based on.

const EXP = new Uint8Array(512);
const LOG = new Uint8Array(256);
{
  let x = 1;
  for (let i = 0; i < 255; i++) {
    EXP[i] = x;
    LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
}

const mul = (x, y) => (x === 0 || y === 0 ? 0 : EXP[LOG[x] + LOG[y]]);
const div = (x, y) => {
  if (y === 0) throw new Error("divide by zero");
  return x === 0 ? 0 : EXP[(LOG[x] + 255 - LOG[y]) % 255];
};
const pow = (x, p) => EXP[(((LOG[x] * p) % 255) + 255) % 255];
const inv = (x) => EXP[255 - LOG[x]];

// polynomials are arrays, highest degree first
const polyScale = (p, x) => p.map((c) => mul(c, x));
function polyAdd(p, q) {
  const n = Math.max(p.length, q.length);
  const r = new Array(n).fill(0);
  for (let i = 0; i < p.length; i++) r[i + n - p.length] = p[i];
  for (let i = 0; i < q.length; i++) r[i + n - q.length] ^= q[i];
  return r;
}
function polyMul(p, q) {
  const r = new Array(p.length + q.length - 1).fill(0);
  for (let j = 0; j < q.length; j++)
    for (let i = 0; i < p.length; i++) r[i + j] ^= mul(p[i], q[j]);
  return r;
}
function polyEval(p, x) {
  let y = p[0];
  for (let i = 1; i < p.length; i++) y = mul(y, x) ^ p[i];
  return y;
}

function syndromes(msg, nsym) {
  const s = [0];
  for (let i = 0; i < nsym; i++) s.push(polyEval(msg, pow(2, i)));
  return s; // leading 0, as reedsolo does
}

function errorLocator(synd, nsym) {
  let errLoc = [1];
  let oldLoc = [1];
  const shift = synd.length - nsym;
  for (let i = 0; i < nsym; i++) {
    const k = i + shift;
    let delta = synd[k];
    for (let j = 1; j < errLoc.length; j++) delta ^= mul(errLoc[errLoc.length - 1 - j], synd[k - j]);
    oldLoc = oldLoc.concat([0]);
    if (delta !== 0) {
      if (oldLoc.length > errLoc.length) {
        const newLoc = polyScale(oldLoc, delta);
        oldLoc = polyScale(errLoc, inv(delta));
        errLoc = newLoc;
      }
      errLoc = polyAdd(errLoc, polyScale(oldLoc, delta));
    }
  }
  while (errLoc.length && errLoc[0] === 0) errLoc.shift();
  if ((errLoc.length - 1) * 2 > nsym) throw new Error("too many errors");
  return errLoc;
}

function findErrors(errLocRev, n) {
  const pos = [];
  for (let i = 0; i < n; i++) if (polyEval(errLocRev, pow(2, i)) === 0) pos.push(n - 1 - i);
  if (pos.length !== errLocRev.length - 1) throw new Error("too many errors (Chien search)");
  return pos;
}

function correctErrata(msg, synd, errPos) {
  const coefPos = errPos.map((p) => msg.length - 1 - p);
  let errLoc = [1];
  for (const i of coefPos) errLoc = polyMul(errLoc, polyAdd([1], [pow(2, i), 0]));
  // error evaluator: (synd reversed * locator) mod x^(nsym+1)
  const nsym = errLoc.length - 1;
  const prod = polyMul(synd.slice().reverse(), errLoc);
  const errEval = prod.slice(Math.max(0, prod.length - (nsym + 1))).reverse();
  const X = coefPos.map((c) => pow(2, -(255 - c)));
  const out = msg.slice();
  for (let i = 0; i < X.length; i++) {
    const xiInv = inv(X[i]);
    let prime = 1;
    for (let j = 0; j < X.length; j++) if (j !== i) prime = mul(prime, 1 ^ mul(xiInv, X[j]));
    if (prime === 0) throw new Error("could not find error magnitude");
    const y = mul(X[i], polyEval(errEval.slice().reverse(), xiInv));
    out[errPos[i]] ^= div(y, prime);
  }
  return out;
}

/** Decode one codeword (array of byte values). Returns {msg, fixed}; throws if unrecoverable. */
export function rsDecode(codeword, nsym) {
  let msg = Array.from(codeword);
  let synd = syndromes(msg, nsym);
  if (synd.every((s) => s === 0)) return { msg: msg.slice(0, -nsym), fixed: 0 };
  const errLoc = errorLocator(synd, nsym);
  const errPos = findErrors(errLoc.slice().reverse(), msg.length);
  msg = correctErrata(msg, synd, errPos);
  synd = syndromes(msg, nsym);
  if (synd.some((s) => s !== 0)) throw new Error("could not correct block");
  return { msg: msg.slice(0, -nsym), fixed: errPos.length };
}
