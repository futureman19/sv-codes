"""make_mono_fixtures.py — SV-0006 mono JS-decoder fixtures.

Writes poc/fixtures_mono/*.rgba + meta.json for svctest_mono.js:
clean render, 90/180/270 rotations, tilt, perspective, blur+noise, 250px
floor, JPEG roundtrip (print-scan proxy), and two phone-sim scenes
(dark surround, dimming, glare, scene rotation — methodology per the
sv-codes skill). Deterministic golden-key envelope, fixed nonce.

Run from the poc venv:  .venv/Scripts/python.exe make_mono_fixtures.py
"""
from __future__ import annotations
import json, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "poc"))
from svcode.codec import Encoder
from svcode.crypto import key_from_hex, pubkey_hex, sha256
from svcode.envelope import Envelope
from svcode.mono import render_frame_mono

OUT = REPO / "poc/fixtures_mono"
OUT.mkdir(parents=True, exist_ok=True)
GOLDEN_KEY_HEX = sha256(b"SV-0001 golden test vector authority").hex()
GOLDEN_NONCE = 1798000000
PAYLOAD = "SV-0006 MONO FIXTURES."

sk = key_from_hex(GOLDEN_KEY_HEX)
env = Envelope(target_id=0x53564331, action=0x00FF, payload=PAYLOAD.encode(),
               nonce=GOLDEN_NONCE)
env.sign(sk)
enc = Encoder(env.serialize())
assert enc.static, f"payload must fit one static frame (K={enc.k})"
seed, bits = enc.frame_bits(0)

def bits_hex(bs):
    out = bytearray(len(bs) // 8)
    for i, b in enumerate(bs):
        if b: out[i >> 3] |= 0x80 >> (i & 7)
    return bytes(out).hex()

EXPECT = bits_hex(bits)
clean = render_frame_mono(bits, scale=10)   # 720x720 (64+8 quiet cells)
print(f"clean render {clean.size}, K={enc.k}, seed={seed}, envelope {len(env.serialize())}B")

cases, negatives = [], []
def save(img: Image.Image, name: str, note: str, negative: bool = False):
    a = np.array(img.convert("RGB"))
    alpha = np.full((*a.shape[:2], 1), 255, np.uint8)
    fname = f"{name}.rgba"
    (OUT / fname).write_bytes(np.concatenate([a, alpha], axis=2).tobytes())
    row = {"file": fname, "width": a.shape[1], "height": a.shape[0], "note": note}
    (negatives if negative else cases).append(row)

def arr_to_img(a: np.ndarray) -> Image.Image:
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))

src = np.array(clean)  # RGB HxWx3

# 1. clean
save(clean, "mono_clean", "pristine render, 720px")
# 2-4. orthogonal rotations
for k in (1, 2, 3):
    save(arr_to_img(np.rot90(src, k)), f"mono_rot{90*k}", f"image rotated {90*k} deg (core-weight resolution)")
# 5. in-plane tilt — pad FIRST: rotating an unpadded canvas clips the code
# corners out of frame (all 4 finders must be fully visible — framing rule).
padded = Image.new("RGB", (880, 880), (255, 255, 255))
padded.paste(clean, (80, 80))
tilt = padded.rotate(12, resample=Image.BICUBIC, expand=False, fillcolor=(255, 255, 255))
save(tilt, "mono_tilt12", "12 deg in-plane rotation (padded canvas, no clipping)")
# 6. perspective (PIL QUAD via coefficients)
def persp(img: Image.Image, coeffs_src, dst_size):
    # PIL.transform PERSPECTIVE maps output->input; compute via numpy lstsq
    (x0,y0),(x1,y1),(x2,y2),(x3,y3) = coeffs_src
    W,H = dst_size
    A = []
    for (X,Y),(x,y) in [((0,0),(x0,y0)),((W,0),(x1,y1)),((W,H),(x2,y2)),((0,H),(x3,y3))]:
        A.append([X,Y,1,0,0,0,-x*X,-x*Y]); A.append([0,0,0,X,Y,1,-y*X,-y*Y])
    b = [x0,y0,x1,y1,x2,y2,x3,y3]
    coef = np.linalg.solve(np.array(A,float), np.array(b,float))
    return img.transform((W,H), Image.PERSPECTIVE, list(coef), resample=Image.BICUBIC, fillcolor=(255,255,255))
pw, ph = padded.size
pimg = persp(padded, [(70,50),(pw-40,90),(pw-90,ph-50),(50,ph-90)], (pw,ph))
save(pimg, "mono_persp", "perspective warp, corners asymmetric (padded, no clipping)")
# 7. blur + noise
bl = np.array(clean.filter(ImageFilter.GaussianBlur(1.4))).astype(np.int16)
rng = np.random.default_rng(3)
bl += rng.integers(-14, 15, bl.shape[:2] + (1,), dtype=np.int16)
save(arr_to_img(bl), "mono_blur_noise", "gaussian blur 1.4 + noise +/-14")
# 8. 250px floor
save(clean.resize((250, 250), Image.LANCZOS), "mono_down250", "downscaled to 250px")
# 9. JPEG q75 roundtrip (print/scan proxy)
jp = OUT / "_mono_jpeg.jpg"
clean.save(jp, "JPEG", quality=75)
save(Image.open(jp).convert("RGB"), "mono_jpeg75", "JPEG q75 recompression")
jp.unlink()

# 10-11. phone-sim scenes (skill methodology: paste on dark canvas, rotate SCENE)
def scene(size: int, angle: float, glare: bool = True, dim: float = 0.9) -> Image.Image:
    c = clean.resize((size, size), Image.LANCZOS)
    canvas = Image.new("RGB", (1600, 1600), (26, 26, 32))
    canvas.paste(c, ((1600 - size) // 2, (1600 - size) // 2))
    canvas = canvas.rotate(angle, resample=Image.BICUBIC)
    cam = canvas.crop((320, 560, 1280, 1280))          # 960x720 around center
    cam = cam.filter(ImageFilter.GaussianBlur(0.8))
    a = np.array(cam).astype(np.float32) * dim
    rng2 = np.random.default_rng(9)
    a += rng2.integers(-8, 9, a.shape[:2] + (1,), dtype=np.int16).astype(np.float32)
    cam = arr_to_img(a)
    if glare:
        ov = Image.new("L", cam.size, 0)
        d = ImageDraw.Draw(ov)
        d.ellipse([40, 480, 360, 700], fill=64)        # bottom-LEFT (never on TR analog)
        ov = ov.filter(ImageFilter.GaussianBlur(40))
        cam = Image.composite(Image.new("RGB", cam.size, (255,255,255)), cam, ov)
    return cam.resize((960, 540), Image.LANCZOS)        # scanner.js canvas scale
save(scene(420, 3), "mono_scene_420", "phone-sim: 420px code, 3 deg scene rot, glare, dim 0.9")
save(scene(300, -14), "mono_scene_300rot", "phone-sim hard: 300px code, -14 deg scene rot")

# negative: mirrored (flip) must NOT decode as mono (weight order reverses)
save(arr_to_img(src[:, ::-1]), "mono_mirror_neg", "mirrored: cyclic weight check must reject", negative=True)

# negative: clipped corners (rotated then center-cropped to the code box) —
# the phone-framing failure mode: partial finders must NOT decode
clipped = padded.rotate(12, resample=Image.BICUBIC).crop((80, 80, 800, 800))
save(clipped, "mono_clipped_neg", "corners cropped out of frame: must reject", negative=True)

meta = {
    "authority_pubkey": pubkey_hex(sk),
    "payload": PAYLOAD,
    "frame_bits": len(bits),
    "expect_bits_hex": EXPECT,
    "cases": cases,
    "negatives": negatives,
}
(OUT / "meta.json").write_text(json.dumps(meta, indent=1))
print(f"wrote {len(cases)} cases + {len(negatives)} negative(s) to {OUT}")
