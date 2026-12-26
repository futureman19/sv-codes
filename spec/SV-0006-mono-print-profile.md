# SV-0006: Mono Print Profile

**Status: STABLE** (promoted 2026-12-26 after: Python battery 32/32 incl. 11 mono gates · JS mono harness 62/62 incl. encoder↔decoder parity · rebuilt core battery 24/24 (SV-0001 fixtures + 7 NFT pieces, sig VALID) · inlay 21/21 · gauntlet 13/13 · phone-sim scene fixtures (420px/3°, 300px/−14°, glare, dim) bit-exact · production proof on svcode.org: live mono toggle → page's own decoder → 2,704 bits → SIGNATURE VALID, zero chromatic anchors; chromatic regression VALID on the same page)
**Date:** 2026-12-26 · **Supersedes nothing** — companion print profile to SV-0001
**Physical print QA (user-side, informational):** laser-print `poc/make_print_sheet.py` output at 25 mm and 60 mm and scan — the last real-world gate, mirrors SV-0005's physical phone QA.

## 1. Purpose

SV-0001 relies on four chromatic anchors (cyan/magenta/yellow/red) for detection
and free orientation. Chromatic anchors do not survive monochrome print media
(laser print, newspaper, embossing, etched metal, single-color vinyl stickers).
SV-0006 replaces the chromatic anchors with achromatic box-in-box finders while
carrying the **identical SV-0001 frame** — same 2,704-bit payload packing, same
BMP envelope, same Luby fountain stream, same content types.

SV-0006 is a *print profile*, not a new payload format. A SV-0006 code and a
SV-0001 code with the same bits carry the same message.

## 2. Layout (normative)

- Grid: 64×64 cells. Quiet zone: ≥4 cells of white on all sides (RECOMMENDED).
- Payload: rows 6..57 × cols 6..57 (52×52 = 2,704 bits), row-major, packed
  exactly per SV-0001 §3 (seed, content_type, K, ten 256-bit symbols).
- Finders: four 6×6 blocks at origins TL (0,0), TR (0,58), BL (58,0), BR (58,58).
  - Ring: outer 6×6 border, 1 cell thick, black.
  - Interior: 4×4 white.
  - Identity core: 2×2 at block cells (2,2)..(3,3).
- Capacity: finders occupy rows/cols 0..5 and 58..63 only — the payload region
  is untouched, so all ten 256-bit slots are clean. K ≤ 10 (static, seed 0) or
  K > 10 (fountain, seeds ≥ 1) exactly as SV-0001. Max single-frame message
  remains ~227 bytes.

## 3. Identity core and rotation resolution (normative)

The core of each finder contains W black cells of its 4 cells, filled
row-major, where W encodes the canonical corner:

| Corner | Weight W |
|--------|----------|
| TL     | 1        |
| TR     | 2        |
| BR     | 3        |
| BL     | 4        |

Rationale: rotation preserves each core's weight while cycling corner
positions, so the observed clockwise weight tuple is a cyclic shift of
(1,2,3,4), and the shift amount uniquely determines image rotation (0°/90°/
180°/270°). A scheme whose per-corner patterns form a rotation-closed set
(e.g. one black cell positioned per corner) is ambiguous and MUST NOT be used.

The decoder:
1. Detects four ring candidates (external contour, exactly one interior hole,
   hole-to-side ratio ≈ 4/6, roughly square bbox).
2. Pre-labels corners geometrically (sort centroids by y then x).
3. Homography-warps finder centroids to canonical centers (3.0, 3.0) /
   (61.0, 61.0) cell coordinates on a 640×640 canonical image (WARP_SCALE 10).
4. Reads the four 2×2 core weights (center-50% cell sampling, Otsu threshold
   on the warped image).
5. If the clockwise tuple is not a cyclic shift of (1,2,3,4), decoding fails
   (this also rejects non-SV-0006 box artifacts). Otherwise re-labels the
   centroids by the resolved rotation and re-warps.
6. Extracts the 2,704 payload bits per SV-0001 §6 (unchanged).

Mirrored (flipped) images are NOT supported: mirroring reverses the clockwise
order and no shift of (1,2,3,4) matches; decoders MUST reject mirrored codes.

## 4. Format disambiguation (normative)

Detection paths are disjoint:
- SV-0001 chromatic anchors are solid 4×4 blocks — no interior hole — and are
  rejected by the SV-0006 ring filter.
- SV-0006 finders are achromatic (S < 204 HSV) and are rejected by the SV-0001
  chromatic masks.

A combined decoder MAY run both paths; either order is safe.

## 5. Detection notes (informative, prototype experience)

- On a pure two-level source image OpenCV Otsu ties across all thresholds and
  returns 0; build the black mask from the THRESH_BINARY_INV output, never
  from `gray < theta`. Warped (interpolated) images have a gray continuum and
  are safe either way.
- Payload cell (6,6) corner-touches the TL finder at (5,5); under
  8-connectivity this merges the ring with payload blobs. A 1-px erosion
  breaks the bridge but eats thin rings at ~250 px scans (3.5 px cells).
  Two-pass detection: no erosion first, erode-1 fallback when the candidate
  count ≠ 4.
- A ring's outer contour encloses its hole (contourArea ≈ bbox area); the
  box-in-box signature is the HOLE ratio, not a fill fraction.

## 6. Reference implementation

- `poc/svcode/mono.py` — `render_frame_mono`, `decode_mono_image`,
  `find_anchors_mono`, `MonoDecodeError`.
- `poc/tests/test_mono.py` — 11 gates: clean roundtrip, 90/180/270 rotation,
  ±15° in-plane rotation, perspective warp, blur+noise, 250 px downscale,
  chromatic-SV-0001 rejection, noise rejection, frame-packing identity.
  All bit-exact with signature verification through the BMP envelope.
- `poc/make_mono_mock.py` — self-gated prototype generator (decodes its own
  distorted renders before writing).

## 7. Promotion record (was "Remaining before STABLE")

1. ✅ JS decoder support (`docs/js/decoder.js`: `monoStats`, `monoRotation`,
   `decodeMonoImageData`; `findAnchors`/`decodeImageData` fall back to the
   mono path when chromatic anchors miss) + fixtures `poc/fixtures_mono/`
   (deterministic golden-key, fixed nonce) + committed harness
   `poc/js_tests/svctest_mono.js` (62 checks) + rebuilt core battery
   `poc/js_tests/svctest_battery.js` (24 checks — replaces the per-piece NFT
   harnesses lost to scratch pruning). Full battery re-run green.
2. ✅ Site integration: "mono print profile (SV-0006)" toggle on the live
   transmitter demo (encoder.js `drawFrame(canvas, bits, {mono:true})`),
   PWA shell v9. `poc/make_print_sheet.py` renders the physical QA sheet.
3. ✅ Phone-sim gauntlet: scene fixtures per the standing methodology
   (dark surround, dim 0.9, glare bottom-left, 3°/−14° scene rotation,
   960×540 scanner-canvas scale) decode bit-exact; clipped-corner and
   mirrored frames correctly REJECT (framing rule: all 4 finders fully
   visible, mirroring unsupported per §3).
4. ✅ Production proof on svcode.org: live page, mono toggle on → the page's
   own decoder reads its own canvas → 2,704 bits → stream solves →
   SIGNATURE VALID (golden test authority), chromatic anchors absent;
   chromatic mode re-verified VALID on the same page.

Remaining (user-side, informational): physical laser-print scan at 25 mm
and 60 mm.

## 8. Detection-scale limits (empirical, from the fixture battery)

- JS fill-fraction window must stay wide ([0.30, 0.80]): a ring rotated
  12–22° drops to ~0.34–0.40 fill in its axis-aligned bbox. The
  rotation-invariant gates are interior whiteness + core weights.
- Rotating/perspective-warping fixture sources must PAD first — warping an
  unpadded canvas clips finder corners out of frame (that is the framing
  rule, not a decoder bug; the clipped fixture is a committed negative).
- 250 px full-image floor decodes bit-exact (JS + Python).
