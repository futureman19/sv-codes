/* decoder.js — SV-0001 §6 receiver pipeline in pure JS (no OpenCV):
   HSV anchor masking -> centroids -> homography -> majority-vote binarize
   -> frame parse -> LT solve -> CRC32 -> BMP envelope parse + ECDSA verify.

   Verified bit-exact against the Python reference via poc/fixtures/. */
"use strict";
const SVDec = (() => {
const S = (typeof module !== "undefined") ? require("./svc.js") : SVC;

/* RGB -> HSV (OpenCV scale: H 0-179, S/V 0-255). Returns hue class or -1. */
function classify(r, g, b){
  const max = Math.max(r, g, b), min = Math.min(r, g, b);
  const d = max - min;
  if (d * 255 < 204 * max) return -1;          // S < 204/255 -> not anchor (matches Python)
  if (max < 204) return -1;                    // V < 80%
  let h;
  if (max === r)      h = 30 * (((g - b) / d) % 6);
  else if (max === g) h = 30 * ((b - r) / d + 2);
  else                h = 30 * ((r - g) / d + 4);
  if (h < 0) h += 180;
  if (h >= 75 && h <= 105)  return 0;          // TL cyan (liberal: survives night-light shift)
  if (h >= 135 && h <= 165) return 1;          // TR magenta
  if (h >= 20 && h <= 40)   return 2;          // BL yellow
  if (h <= 8 || h >= 172)   return 3;          // BR red
  return -1;
}

/* Find anchor centroids + hue-mask areas in RGBA image data.
   Areas are rotation-invariant, so they give the cell pitch even for
   rotated grids — that is how the grid size (64 vs 96) is inferred. */
function anchorStats(data, width, height){
  const sumX = [0,0,0,0], sumY = [0,0,0,0], cnt = [0,0,0,0];
  const step = 2;                              // sample every 2nd pixel for speed
  for (let y = 0; y < height; y += step){
    const row = y * width * 4;
    for (let x = 0; x < width; x += step){
      const i = row + x * 4;
      const cls = classify(data[i], data[i+1], data[i+2]);
      if (cls >= 0){ cnt[cls]++; sumX[cls] += x; sumY[cls] += y; }
    }
  }
  const minArea = Math.max(12, (width * height) / (step * step) * 0.00005);
  const pts = [], areas = [];
  for (let c = 0; c < 4; c++){
    if (cnt[c] < minArea) return null;
    pts.push([sumX[c] / cnt[c], sumY[c] / cnt[c]]);
    areas.push(cnt[c] * step * step);
  }
  return {pts, areas};
}

/* Find anchor centroids in RGBA image data. Returns [tl,tr,bl,br] or null.
   Chromatic first; falls back to SV-0006 mono finder centroids so the
   camera loop's overlay + gating work for both profiles. */
function findAnchors(data, width, height){
  const s = anchorStats(data, width, height);
  if (s) return s.pts;
  const m = monoStats(data, width, height);
  return m ? m.pts : null;
}

/* Grid configurations: SV-0001 (64) and SV-0005 QR-inlay (96). */
const GRIDS = {
  64: { GRID: 64, INNER: 52, OFFSET: 6, FRAME_BITS: 2704, inlay: null },
  96: { GRID: 96, INNER: 84, OFFSET: 6, FRAME_BITS: 40 + 24 * 256,
        inlay: { cells: 29, origin: 27 } },   // canonical SV-0005 inlay
};
function gridFor(areas, pts){
  let pitch = 0;
  for (const a of areas) pitch += Math.sqrt(a / 16);   // anchor = 4x4 cells
  pitch /= 4;
  if (!(pitch > 0)) return null;
  const spanX = Math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]);
  const spanY = Math.hypot(pts[2][0] - pts[0][0], pts[2][1] - pts[0][1]);
  const est = ((spanX + spanY) / 2) / pitch + 4;       // span = (GRID-4)*pitch
  let best = null, bd = 1e9;
  for (const g of [64, 96]){ const d = Math.abs(est - g); if (d < bd){ bd = d; best = g; } }
  return bd <= 6 ? GRIDS[best] : null;
}
/* Confidence-scored grid selection: sample the frame under BOTH candidate
   grids and keep the one whose cell means are more bipolar. The true grid
   lands each sample inside one printed cell (means near the rails); the
   wrong grid straddles cells (means mid-gray). Immune to anchor shape art
   (circular gem anchors defeat area-based pitch estimates). */
function gridConfidence(means){
  let mLo = 255, mHi = 0;
  for (const m of means){ if (m < mLo) mLo = m; if (m > mHi) mHi = m; }
  const span = mHi - mLo;
  if (span < 40) return {conf: -1, mLo, mHi};          // no contrast
  const theta = (mLo + mHi) / 2;
  let acc = 0;
  for (const m of means) acc += Math.min(1, Math.abs(m - theta) / (0.25 * span));
  return {conf: acc / means.length, mLo, mHi};
}

/* 4-point homography (DLT, h33 = 1): canonical cell coords -> image pixels */
function solveHomography(src, dst){
  // src/dst: [[x,y] x4] order tl,tr,bl,br
  const A = [], Bv = [];
  for (let i = 0; i < 4; i++){
    const [x, y] = src[i], [X, Y] = dst[i];
    A.push([x, y, 1, 0, 0, 0, -X*x, -X*y]); Bv.push(X);
    A.push([0, 0, 0, x, y, 1, -Y*x, -Y*y]); Bv.push(Y);
  }
  // Gaussian elimination with partial pivoting
  const n = 8;
  for (let col = 0; col < n; col++){
    let piv = col;
    for (let r = col+1; r < n; r++) if (Math.abs(A[r][col]) > Math.abs(A[piv][col])) piv = r;
    if (Math.abs(A[piv][col]) < 1e-12) return null;
    [A[col], A[piv]] = [A[piv], A[col]]; [Bv[col], Bv[piv]] = [Bv[piv], Bv[col]];
    for (let r = 0; r < n; r++){
      if (r === col) continue;
      const f = A[r][col] / A[col][col];
      for (let c = col; c < n; c++) A[r][c] -= f * A[col][c];
      Bv[r] -= f * Bv[col];
    }
  }
  const h = new Array(8);
  for (let i = 0; i < n; i++) h[i] = Bv[i] / A[i][i];
  return h;
}
function applyH(h, x, y){
  const w = h[6]*x + h[7]*y + 1;
  return [(h[0]*x + h[1]*y + h[2]) / w, (h[3]*x + h[4]*y + h[5]) / w];
}

function gray(data, width, x, y){
  const xi = Math.round(x), yi = Math.round(y);
  const height = data.length / (4 * width);
  if (xi < 0 || yi < 0 || xi >= width || yi >= height) return 255;
  const i = (yi * width + xi) * 4;
  return 0.299*data[i] + 0.587*data[i+1] + 0.114*data[i+2];
}

/* Full frame decode: RGBA data -> payload bits (2,704 for SV-0001 grids,
   6,184 for SV-0005 inlay grids), or null. Grid size is inferred from the
   anchor pitch; inlay cells are skipped per the canonical SV-0005 layout.
   Chromatic anchors are tried first; when they miss, the SV-0006 mono
   print profile (box-in-box finders) gets its own detection pass. */
function decodeImageData(data, width, height){
  const st = anchorStats(data, width, height);
  if (!st) return decodeMonoImageData(data, width, height);

  // block-averaged sampling (4x4 sub-samples, central 50% of each cell)
  const SUB = [-0.225, -0.075, 0.075, 0.225];
  function sampleCells(cfg){
    const canonical = [[2,2],[cfg.GRID-2,2],[2,cfg.GRID-2],[cfg.GRID-2,cfg.GRID-2]];
    const H = solveHomography(canonical, st.pts);
    if (!H) return null;
    const cells = [];
    if (!cfg.inlay){
      for (let i = 0; i < cfg.FRAME_BITS; i++)
        cells.push([cfg.OFFSET + Math.floor(i / cfg.INNER), cfg.OFFSET + (i % cfg.INNER)]);
    } else {
      const o = cfg.inlay.origin, n = cfg.inlay.cells;
      outer: for (let r = 0; r < cfg.INNER; r++){
        for (let c = 0; c < cfg.INNER; c++){
          if (r >= o && r < o + n && c >= o && c < o + n) continue;
          cells.push([cfg.OFFSET + r, cfg.OFFSET + c]);
          if (cells.length === cfg.FRAME_BITS) break outer;
        }
      }
    }
    const means = new Float32Array(cells.length);
    for (let i = 0; i < cells.length; i++){
      const [r, c] = cells[i];
      let acc = 0;
      for (const dy of SUB) for (const dx of SUB){
        const [X, Y] = applyH(H, c + 0.5 + dx, r + 0.5 + dy);
        acc += gray(data, width, X, Y);
      }
      means[i] = acc / 16;
    }
    return means;
  }

  // try both grids; the true one reads near the rails (midpoint-of-extremes
  // threshold — Otsu splits multi-modal art and is banned by the format contract)
  let best = null;
  for (const g of [64, 96]){
    const cfg = GRIDS[g];
    const means = sampleCells(cfg);
    if (!means) continue;
    const {conf, mLo, mHi} = gridConfidence(means);
    if (best && conf <= best.conf) continue;
    best = {conf, means, mLo, mHi, n: means.length};
  }
  if (!best || best.conf < 0.6) return null;
  const thetaB = (best.mLo + best.mHi) / 2;
  const bits = new Uint8Array(best.n);
  for (let i = 0; i < best.n; i++) bits[i] = best.means[i] < thetaB ? 1 : 0;
  return bits;
}

/* Stream decoder: accumulate frames -> envelope. verify via authority pubkey(s). */
class StreamScanner {
  constructor(authorityPubHex){
    this.lts = new Map();                      // K -> LTDecoder
    // accepts one hex string or an array of them (issuer registry)
    const pubs = Array.isArray(authorityPubHex) ? authorityPubHex
               : authorityPubHex ? [authorityPubHex] : [];
    this.authorities = pubs.map(p => ({hex: p, Q: S.parsePubkey(p)}));
    this.framesSeen = 0;
    this.lastK = null;
  }
  feedBits(bits){
    const {seed, ctype, K, symbols} = S.unpackFrameAuto(bits);
    this.framesSeen++; this.lastK = K;
    if (!this.lts.has(K)) this.lts.set(K, new S.LTDecoder(K));
    const lt = this.lts.get(K);
    for (let slot = 0; slot < symbols.length; slot++){
      const sym = symbols[slot];
      if (sym.every(b => b === 0)) continue;
      if (lt.add(seed, slot, sym)){
        const solved = lt.solved();
        if (!solved) continue;
        const buf = concatBytes(solved);
        let content;
        try { content = S.parseStream(buf); }
        catch (e) { this.lts.delete(K); return null; }  // mixed streams: reset K
        const env = S.parseEnvelope(content);
        let sig, issuer = null;
        if (env.signature.every(b => b === 0)) sig = "demo";
        else if (this.authorities.length){
          const digest = S.envelopeDigest(content);
          sig = "invalid";
          for (const a of this.authorities){
            if (S.ecdsaVerify(a.Q, env.signature, digest)){ sig = "valid"; issuer = a.hex; break; }
          }
        }
        else sig = "unverified";
        return {env, ctype, sig, issuer};
      }
    }
    return null;
  }
  progress(){
    if (this.lastK === null || !this.lts.has(this.lastK)) return null;
    return [this.lts.get(this.lastK).count(), this.lastK];
  }
}
function concatBytes(arrs){
  let n = 0; for (const a of arrs) n += a.length;
  const out = new Uint8Array(n); let o = 0;
  for (const a of arrs){ out.set(a, o); o += a.length; }
  return out;
}

/* ================= SV-0006 mono print profile ================= */
/* Achromatic 6x6 box-in-box corner finders, identity-core weights
   TL=1 TR=2 BR=3 BL=4 black cells -> cyclic shift resolves rotation.
   Same 2,704-bit SV-0001 frame. Spec: spec/SV-0006-mono-print-profile.md */
const MONO_CANON = [[3,3],[61,3],[3,61],[61,61]];   // finder centers, cell coords [x,y], tl tr bl br
const MONO_WEIGHTS = [1,2,3,4];                      // clockwise tl,tr,br,bl
const MONO_ORIGINS = [[0,0],[0,58],[58,58],[58,0]];  // [r0,c0] clockwise tl,tr,br,bl

/* Otsu with tie-averaging: on a pure two-level image every threshold in a
   range ties; return the range midpoint (a bare first-max would give 0 and
   `gray < 0` reads nothing — the Python-side pitfall, avoided here). */
function otsuTieAvg(grayArr, n){
  const hist = new Int32Array(256);
  for (let i = 0; i < n; i++) hist[grayArr[i] & 255]++;
  let best = -1, lo = 0, hi = 0;
  let w0 = 0, sum = 0, sumAll = 0;
  for (let t = 0; t < 256; t++) sumAll += t * hist[t];
  for (let t = 0; t < 256; t++){
    w0 += hist[t];
    if (w0 === 0) continue;
    const w1 = n - w0;
    if (w1 === 0) break;
    sum += t * hist[t];
    const m0 = sum / w0, m1 = (sumAll - sum) / w1;
    const sigma = w0 * w1 * (m0 - m1) * (m0 - m1);
    if (sigma > best + 1e-9){ best = sigma; lo = t; hi = t; }
    else if (Math.abs(sigma - best) <= 1e-9 && t === hi + 1){ hi = t; }
  }
  return (lo + hi) / 2;
}

/* Connected-component ring detection: returns {pts:[tl,tr,bl,br], theta}
   with geometric pre-labeling (rotation resolved later by core weights),
   or null. 4-connectivity keeps finder rings separate from payload blobs
   that corner-touch them diagonally (no erosion needed). */
function monoStats(data, width, height){
  const n = width * height;
  const g = new Uint8Array(n);
  let lo = 255, hi = 0;
  for (let i = 0; i < n; i++){
    const p = i * 4;
    const v = (0.299*data[p] + 0.587*data[p+1] + 0.114*data[p+2]) | 0;
    g[i] = v; if (v < lo) lo = v; if (v > hi) hi = v;
  }
  if (hi - lo < 40) return null;                     // no contrast
  const theta = otsuTieAvg(g, n);
  const labels = new Int32Array(n);                  // 0 = unlabeled/light
  const cands = [];
  const minPx = Math.max(20, n * 0.00002);           // ring pixel floor
  const maxPx = n * 0.12;
  const stack = new Int32Array(n);
  let label = 0;
  for (let seed = 0; seed < n; seed++){
    if (g[seed] >= theta || labels[seed]) continue;
    label++;
    let sp = 0; stack[sp++] = seed; labels[seed] = label;
    let area = 0, sumX = 0, sumY = 0;
    let x0 = width, y0 = height, x1 = 0, y1 = 0;
    while (sp > 0){
      const idx = stack[--sp];
      const x = idx % width, y = (idx / width) | 0;
      area++; sumX += x; sumY += y;
      if (x < x0) x0 = x; if (x > x1) x1 = x;
      if (y < y0) y0 = y; if (y > y1) y1 = y;
      if (x > 0          && g[idx-1]     < theta && !labels[idx-1])     { labels[idx-1]     = label; stack[sp++] = idx-1; }
      if (x < width-1    && g[idx+1]     < theta && !labels[idx+1])     { labels[idx+1]     = label; stack[sp++] = idx+1; }
      if (y > 0          && g[idx-width] < theta && !labels[idx-width]) { labels[idx-width] = label; stack[sp++] = idx-width; }
      if (y < height-1   && g[idx+width] < theta && !labels[idx+width]) { labels[idx+width] = label; stack[sp++] = idx+width; }
    }
    if (area < minPx || area > maxPx) continue;
    const bw = x1 - x0 + 1, bh = y1 - y0 + 1;
    const aspect = bw / bh;
    if (aspect < 0.6 || aspect > 1.6) continue;
    // fill is rotation-sensitive (a 12-deg-rotated ring drops to ~0.40 in
    // its axis-aligned bbox; 22 deg ~0.34) so keep this window wide — the
    // rotation-invariant gates are interior whiteness + core weights below
    const fill = area / (bw * bh);
    if (fill < 0.30 || fill > 0.80) continue;        // ring = 20/36 ~ 0.556 unrotated
    // interior whiteness: middle 4/6 of bbox must be mostly light
    // (2x2 core contributes at most 4/16 dark)
    const ix0 = Math.round(x0 + bw/6), ix1 = Math.round(x1 - bw/6);
    const iy0 = Math.round(y0 + bh/6), iy1 = Math.round(y1 - bh/6);
    let inner = 0, innerDark = 0;
    for (let y = iy0; y <= iy1; y++){
      const row = y * width;
      for (let x = ix0; x <= ix1; x++){
        inner++;
        if (labels[row + x] === label) innerDark++;
      }
    }
    if (inner === 0) continue;
    const darkFrac = innerDark / inner;
    if (darkFrac > 0.45) continue;                   // solid/holey junk, not box-in-box
    cands.push({x: sumX/area, y: sumY/area, side: (bw+bh)/2, fill, area});
  }
  if (cands.length < 4) return null;
  let four = cands;
  if (cands.length > 4){
    // prefer the four most ring-like, then the widest-spanning quad
    cands.sort((a,b) => Math.abs(a.fill-0.556) - Math.abs(b.fill-0.556));
    const pool = cands.slice(0, Math.min(10, cands.length));
    let bestQ = null, bestA = -1;
    for (let a = 0; a < pool.length; a++)
      for (let b = a+1; b < pool.length; b++)
        for (let c = b+1; c < pool.length; c++)
          for (let d = c+1; d < pool.length; d++){
            const q = [pool[a],pool[b],pool[c],pool[d]];
            // quad area via shoelace on ordered hull of the 4 pts
            const A = quadArea(q);
            if (A > bestA){ bestA = A; bestQ = q; }
          }
    if (!bestQ) return null;
    four = bestQ;
  }
  // geometric pre-label: sort by y, split top/bottom, sort each by x
  const s = four.slice().sort((p,q) => p.y - q.y);
  const top = s.slice(0,2).sort((p,q) => p.x - q.x);
  const bot = s.slice(2,4).sort((p,q) => p.x - q.x);
  return {pts: [[top[0].x,top[0].y],[top[1].x,top[1].y],[bot[0].x,bot[0].y],[bot[1].x,bot[1].y]], theta};
}
function quadArea(q){
  // order points by angle around centroid, then shoelace
  const cx = (q[0].x+q[1].x+q[2].x+q[3].x)/4, cy = (q[0].y+q[1].y+q[2].y+q[3].y)/4;
  const p = q.slice().sort((a,b) => Math.atan2(a.y-cy, a.x-cx) - Math.atan2(b.y-cy, b.x-cx));
  let A = 0;
  for (let i = 0; i < 4; i++){
    const j = (i+1) % 4;
    A += p[i].x * p[j].y - p[j].x * p[i].y;
  }
  return Math.abs(A) / 2;
}

/* Read 2x2 identity core weights via homography; returns rotation shift
   s (observed[i] == MONO_WEIGHTS[(i - s + 4) % 4]) or -1 if not mono. */
function monoRotation(data, width, height, pts, theta){
  const H = solveHomography(MONO_CANON, pts);
  if (!H) return -1;
  const order = [0,1,2,3];                           // clockwise tl,tr,br,bl
  const weights = [];
  for (const j of order){
    const [r0, c0] = MONO_ORIGINS[j];
    let dark = 0;
    for (const dr of [2,3]) for (const dc of [2,3]){
      const [X, Y] = applyH(H, c0 + dc + 0.5, r0 + dr + 0.5);
      if (gray(data, width, X, Y) < theta) dark++;
    }
    weights.push(dark);
  }
  for (let s = 0; s < 4; s++){
    let ok = true;
    for (let i = 0; i < 4; i++) if (weights[i] !== MONO_WEIGHTS[(i - s + 4) % 4]) { ok = false; break; }
    if (ok) return s;
  }
  return -1;
}

/* SV-0006 decode: RGBA -> 2,704 payload bits or null. */
function decodeMonoImageData(data, width, height){
  const st = monoStats(data, width, height);
  if (!st) return null;
  const s = monoRotation(data, width, height, st.pts, st.theta);
  if (s < 0) return null;                            // not a mono code (or mirrored)
  // st.pts is [tl,tr,bl,br]; clockwise tl,tr,br,bl = indices [0,1,3,2].
  // Observed clockwise position i holds canonical corner (i - s) % 4.
  const CLK = [0,1,3,2];
  const relabeled = [null,null,null,null];
  for (let i = 0; i < 4; i++){
    const j = (i - s + 4) % 4;                       // canonical clockwise index
    relabeled[CLK[j]] = st.pts[CLK[i]];
  }
  const H = solveHomography(MONO_CANON, relabeled);
  if (!H) return null;
  const SUB = [-0.225, -0.075, 0.075, 0.225];
  const GRID64 = GRIDS[64];
  const means = new Float32Array(GRID64.FRAME_BITS);
  for (let i = 0; i < GRID64.FRAME_BITS; i++){
    const r = GRID64.OFFSET + Math.floor(i / GRID64.INNER);
    const c = GRID64.OFFSET + (i % GRID64.INNER);
    let acc = 0;
    for (const dy of SUB) for (const dx of SUB){
      const [X, Y] = applyH(H, c + 0.5 + dx, r + 0.5 + dy);
      acc += gray(data, width, X, Y);
    }
    means[i] = acc / 16;
  }
  const {conf, mLo, mHi} = gridConfidence(means);
  if (conf < 0.6) return null;
  const thetaB = (mLo + mHi) / 2;
  const bits = new Uint8Array(means.length);
  for (let i = 0; i < means.length; i++) bits[i] = means[i] < thetaB ? 1 : 0;
  return bits;
}

return { classify, findAnchors, anchorStats, gridFor, solveHomography, applyH, decodeImageData, StreamScanner,
         monoStats, monoRotation, decodeMonoImageData };
})();
if (typeof module !== "undefined") module.exports = SVDec;
