"""SV-0006 mono print profile: same 2,704-bit SV-0001 frame, achromatic
box-in-box corner finders instead of chromatic anchors.

Finder (6x6 cells at each grid corner):
    - black ring, 1-cell thick (outer 6x6 border cells)
    - white 4x4 interior
    - 2x2 identity core at block cells (2,2)..(3,3)

Identity core weight (count of black cells, row-major fill) encodes the
canonical corner: TL=1, TR=2, BR=3, BL=4. Weights are preserved under
rotation while corner positions cycle, so the observed clockwise weight
tuple is a cyclic shift of (1,2,3,4) and the shift uniquely resolves
image rotation. (A single-black-cell-per-core scheme is rotation-ambiguous
because the pattern set is closed under 90-degree rotation; distinct
weights 1..4 are not.)

Finder origins: TL (0,0), TR (0,58), BL (58,0), BR (58,58) — finders live
in rows/cols 0..5 and 58..63, entirely outside the payload region 6..57,
so capacity is unchanged from SV-0001 (10 clean slots, K<=10 static).

Payload packing is SV-0001 frame.py verbatim; this module only replaces
render + anchor discovery. Detection paths are disjoint: SV-0001's solid
4x4 chromatic anchors have no interior hole (rejected by the ring filter),
and SV-0006 finders are achromatic (rejected by the HSV masks).
"""

from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

from .decode import WARP_SCALE, DecodeError, extract_bits
from .frame import FRAME_BITS, GRID, pack_frame  # noqa: F401 (pack re-exported)

FINDER = 6  # finder edge in cells
FINDER_ORIGINS = {"tl": (0, 0), "tr": (0, 58), "bl": (58, 0), "br": (58, 58)}
CORE_WEIGHTS = {"tl": 1, "tr": 2, "br": 3, "bl": 4}  # black cells in 2x2 core
CORNER_ORDER = ("tl", "tr", "br", "bl")  # clockwise
EXPECTED_TUPLE = tuple(CORE_WEIGHTS[c] for c in CORNER_ORDER)  # (1,2,3,4)

QUIET_CELLS = 4  # white margin around the grid (print/scan isolation)


class MonoDecodeError(DecodeError):
    pass


# ---------------------------------------------------------------- render

def render_frame_mono(bits: list[int], scale: int = 10) -> Image.Image:
    """Render 2,704 payload bits with mono box-in-box finders.

    Output is (GRID + 2*QUIET_CELLS)*scale px square, white quiet zone.
    """
    if len(bits) != FRAME_BITS:
        raise ValueError(f"expected {FRAME_BITS} bits")
    total = GRID + 2 * QUIET_CELLS
    img = Image.new("RGB", (total * scale, total * scale), (255, 255, 255))
    px = img.load()
    assert px is not None

    def cell(r: int, c: int, color: tuple[int, int, int]) -> None:
        rr, cc = r + QUIET_CELLS, c + QUIET_CELLS
        for dy in range(scale):
            for dx in range(scale):
                px[cc * scale + dx, rr * scale + dy] = color

    black, white = (0, 0, 0), (255, 255, 255)

    # finders
    for name, (r0, c0) in FINDER_ORIGINS.items():
        for r in range(FINDER):
            for c in range(FINDER):
                on_ring = r in (0, FINDER - 1) or c in (0, FINDER - 1)
                in_core = r in (2, 3) and c in (2, 3)
                if on_ring:
                    cell(r0 + r, c0 + c, black)
                elif in_core:
                    # row-major fill: first CORE_WEIGHTS[name] cells black
                    idx = (r - 2) * 2 + (c - 2)
                    cell(r0 + r, c0 + c, black if idx < CORE_WEIGHTS[name] else white)
                # else: white interior (already white)

    # payload: 1 = black, 0 = white (rows/cols 6..57)
    for i, bit in enumerate(bits):
        if bit:
            r, c = 6 + i // 52, 6 + i % 52
            cell(r, c, black)
    return img


# ---------------------------------------------------------------- decode

# canonical finder-center positions in warped-image pixels:
# 6x6 finder spanning cells 0..5 centers at 3.0 cells; cells 58..63 at 61.0.
_MONO_A = 3.0 * WARP_SCALE  # 30.0
_MONO_B = 61.0 * WARP_SCALE  # 610.0
MONO_CENTERS = {"tl": (_MONO_A, _MONO_A), "tr": (_MONO_B, _MONO_A),
                "bl": (_MONO_A, _MONO_B), "br": (_MONO_B, _MONO_B)}


def _otsu(bgr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return (gray, black-mask). NOTE: on a pure two-level source image Otsu
    ties across all thresholds and returns 0, so the mask MUST come from the
    THRESH_BINARY_INV output (gray > theta -> 0, else 255), never from a
    hand-written `gray < theta` comparison."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    return gray, mask


def _warp_theta(warped: np.ndarray) -> float:
    """Otsu threshold for a WARPED (interpolated, gray-continuum) image."""
    theta, _ = cv2.threshold(warped, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return float(theta)


def _ring_candidates(mask: np.ndarray, erode_iters: int = 0) -> list[tuple[float, float, float]]:
    """Find box-in-box finder candidates: (cx, cy, side_px).

    Filter: external contour with exactly one interior hole, hole ratio
    near 4/6, roughly square. erode_iters=1 breaks diagonal bridges between
    finder rings and payload blobs (payload cell (6,6) corner-touches the TL
    finder at (5,5)) but eats thin rings at small scan sizes — callers try 0
    first, then 1.
    """
    if erode_iters:
        mask = cv2.erode(mask, np.ones((3, 3), np.uint8), iterations=erode_iters)
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return []
    hier = hierarchy[0]
    h_img, w_img = mask.shape[:2]
    out: list[tuple[float, float, float]] = []
    for idx, cnt in enumerate(contours):
        if hier[idx][3] != -1:  # external only
            continue
        hole = hier[idx][2]  # first child = interior hole
        if hole == -1 or hier[hole][0] != -1:
            continue  # need exactly one hole (the white 4x4 interior)
        x, y, w, h = cv2.boundingRect(cnt)
        if min(w, h) < 12 or max(w, h) > 0.6 * min(w_img, h_img):
            continue
        aspect = w / float(h)
        if not (0.7 <= aspect <= 1.43):
            continue
        # the outer boundary of a ring encloses its hole, so contourArea ~ bbox;
        # the box-in-box signature is the HOLE ratio (4/6 ~= 0.67, erosion widens it)
        hx, hy, hw, hh = cv2.boundingRect(contours[hole])
        side = (w + h) / 2.0
        if not (0.55 <= (hw + hh) / (2.0 * side) <= 0.92):
            continue
        # hole must sit inside the ring bbox
        if hx < x or hy < y or hx + hw > x + w or hy + hh > y + h:
            continue
        m = cv2.moments(cnt)
        if m["m00"] <= 0:
            continue
        out.append((m["m10"] / m["m00"], m["m01"] / m["m00"], side))
    return out


def _pick_four(cands: list[tuple[float, float, float]], shape: tuple[int, int]) -> list[tuple[float, float, float]]:
    """Keep four similar-size candidates near the image extremes."""
    if len(cands) < 4:
        raise MonoDecodeError(f"found {len(cands)} finder candidates, need 4")
    if len(cands) > 4:
        sides = sorted(c[2] for c in cands)
        med = sides[len(sides) // 2]
        cands = [c for c in cands if 0.5 * med <= c[2] <= 2.0 * med]
        if len(cands) < 4:
            raise MonoDecodeError("finder candidates too dissimilar in size")
        # keep the four closest to the convex-hull corners of the candidate set
        pts = np.array([[c[0], c[1]] for c in cands], dtype=np.float32)
        hull = cv2.convexHull(pts)
        if len(hull) < 4:
            raise MonoDecodeError("finder candidates do not span a quad")
        chosen, used = [], set()
        for hp in hull.reshape(-1, 2):
            best, bd = None, None
            for i, c in enumerate(cands):
                if i in used:
                    continue
                d = (c[0] - hp[0]) ** 2 + (c[1] - hp[1]) ** 2
                if bd is None or d < bd:
                    best, bd = i, d
            used.add(best)
            chosen.append(cands[best])
            if len(chosen) == 4:
                break
        if len(chosen) != 4:
            raise MonoDecodeError("could not select 4 finder candidates")
        cands = chosen
    return cands


def _label_corners(cands: list[tuple[float, float, float]]) -> dict[str, tuple[float, float]]:
    """Geometric pre-label: sort by y then x -> tl, tr, bl, br (may be rotated)."""
    s = sorted(cands, key=lambda c: c[1])
    top, bottom = sorted(s[:2], key=lambda c: c[0]), sorted(s[2:], key=lambda c: c[0])
    return {
        "tl": (top[0][0], top[0][1]),
        "tr": (top[1][0], top[1][1]),
        "bl": (bottom[0][0], bottom[0][1]),
        "br": (bottom[1][0], bottom[1][1]),
    }


def _warp(gray: np.ndarray, anchors: dict[str, tuple[float, float]]) -> np.ndarray:
    src = np.array([anchors[k] for k in ("tl", "tr", "bl", "br")], dtype=np.float32)
    dst = np.array([MONO_CENTERS[k] for k in ("tl", "tr", "bl", "br")], dtype=np.float32)
    h, _ = cv2.findHomography(src, dst)
    size = GRID * WARP_SCALE
    return cv2.warpPerspective(gray, h, (size, size))


def _read_core_weights(warped: np.ndarray) -> tuple[int, int, int, int]:
    """Read the 2x2 identity cores; return clockwise (tl,tr,br,bl) weights."""
    theta = _warp_theta(warped)
    weights = []
    margin = WARP_SCALE // 4
    span = WARP_SCALE - 2 * margin
    for name in CORNER_ORDER:
        r0, c0 = FINDER_ORIGINS[name]
        dark = 0
        for r in (2, 3):
            for c in (2, 3):
                y = (r0 + r) * WARP_SCALE + margin
                x = (c0 + c) * WARP_SCALE + margin
                block = warped[y:y + span, x:x + span]
                if block.size and float(np.mean(block < theta)) > 0.5:
                    dark += 1
        weights.append(dark)
    return (weights[0], weights[1], weights[2], weights[3])


def _resolve_rotation(observed: tuple[int, int, int, int]) -> int:
    """Cyclic shift s with observed[i] == EXPECTED[(i - s) % 4]; else error."""
    for s in range(4):
        if all(observed[i] == EXPECTED_TUPLE[(i - s) % 4] for i in range(4)):
            return s
    raise MonoDecodeError(f"identity cores {observed} are not a rotation of {EXPECTED_TUPLE}")


def find_anchors_mono(bgr: np.ndarray) -> dict[str, tuple[float, float]]:
    """Locate and rotation-resolve the four mono finders. Raises MonoDecodeError."""
    _, mask = _otsu(bgr)
    cands = _ring_candidates(mask, erode_iters=0)
    if len(cands) != 4:
        cands = _ring_candidates(mask, erode_iters=1)  # diagonal-bridge fallback
    cands = _pick_four(cands, mask.shape)
    anchors = _label_corners(cands)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    warped = _warp(gray, anchors)
    observed = _read_core_weights(warped)
    s = _resolve_rotation(observed)
    if s == 0:
        return anchors
    # observed position i holds canonical corner (i - s) mod 4 ->
    # canonical corner j sits at observed position (j + s) mod 4
    order = ["tl", "tr", "br", "bl"]
    remapped: dict[str, tuple[float, float]] = {}
    for j, name in enumerate(order):
        src_name: str = order[(j + s) % 4]
        remapped[name] = anchors[src_name]
    return remapped


def decode_mono_image(bgr: np.ndarray) -> list[int]:
    """Full mono pipeline: BGR image -> 2,704 payload bits."""
    anchors = find_anchors_mono(bgr)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    warped = _warp(gray, anchors)
    return extract_bits(warped)


def decode_mono_file(path: str) -> list[int]:
    img = cv2.imread(path)
    if img is None:
        raise MonoDecodeError(f"cannot read image: {path}")
    return decode_mono_image(img)
