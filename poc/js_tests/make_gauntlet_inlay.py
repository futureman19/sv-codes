"""make_gauntlet_inlay.py — SV-0005 phone-sim gauntlet frame generator.

Methodology per the sv-codes skill (references/scanning-decoder.md):
- rotate the SCENE (grid pasted on big dark canvas, rotate, crop)
- PIL resize -> GaussianBlur(1) -> +/-14 noise mild frames
- hard case: 500px grid in 960x720 frame, 3 deg rotation, corner glare,
  45% blue-cut (hotspot OFF the anchors: 43% direct washout on the magenta
  anchor pushes it below the classify() saturation gate — a physical loss no
  decoder survives; kept as the glare_kill control frame, expect_null)
Writes raw RGBA frames + gauntlet_meta.json to %TEMP%/sv_gauntlet_inlay
(override with SV_GAUNTLET_DIR); decode them with svctest_gauntlet.js.

Run from the poc venv:  .venv/Scripts/python.exe js_tests/make_gauntlet_inlay.py
"""
from __future__ import annotations
import json, os, sys, tempfile
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "poc"))
from svcode.crypto import key_from_hex, pubkey_hex, sha256
from svcode.envelope import Envelope
from svcode.inlay import encode_inlay_frame, layout_for, render_inlay

OUT = Path(os.environ.get("SV_GAUNTLET_DIR",
          Path(tempfile.gettempdir()) / "sv_gauntlet_inlay"))
OUT.mkdir(parents=True, exist_ok=True)
QR_TARGET = "HTTPS://SVCODE.ORG/I"   # sticker default, uppercase alphanumeric, 20 chars -> v2
PAYLOAD = "SV-0005 PHONE GAUNTLET."
GOLDEN_KEY_HEX = sha256(b"SV-0001 golden test vector authority").hex()
GOLDEN_NONCE = 1791504000

sk = key_from_hex(GOLDEN_KEY_HEX)
env = Envelope(target_id=0x53564331, action=0x00FF, payload=PAYLOAD.encode(),
               nonce=GOLDEN_NONCE)
env.sign(sk)
layout = layout_for(QR_TARGET)
bits = encode_inlay_frame(env.serialize(), layout, seed=1)
clean = render_inlay(bits, layout, scale=10)          # 960x960 PIL RGB
print(f"clean render {clean.size}, QR {layout.qcells}x{layout.qcells} -> inlay {layout.inlay} cells, nslots={layout.nslots}")

def bits_hex(bs):
    out = bytearray(len(bs) // 8)
    for i, b in enumerate(bs):
        if b: out[i >> 3] |= 0x80 >> (i & 7)
    return bytes(out).hex()

def save(img: Image.Image, name: str, note: str):
    a = np.array(img.convert("RGB"))
    alpha = np.full((*a.shape[:2], 1), 255, np.uint8)
    (OUT / f"{name}.rgba").write_bytes(np.concatenate([a, alpha], axis=2).tobytes())
    return {"file": f"{name}.rgba", "width": a.shape[1], "height": a.shape[0], "note": note}

def noise(a: np.ndarray, amp: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = rng.integers(-amp, amp + 1, a.shape[:2] + (1,), dtype=np.int16)
    return np.clip(a.astype(np.int16) + n, 0, 255).astype(np.uint8)

def resized(px: int) -> Image.Image:
    return clean.resize((px, px), Image.LANCZOS)

def scene_rotate(angle: float, scale_px: int = 700) -> Image.Image:
    grid = resized(scale_px)
    canvas = Image.new("RGB", (1600, 1600), (24, 24, 24))
    canvas.paste(grid, ((1600 - scale_px) // 2, (1600 - scale_px) // 2))
    canvas = canvas.rotate(angle, resample=Image.BICUBIC, expand=False)
    return canvas.crop((160, 320, 1440, 1280))          # 1280x960 around center

def blue_cut(img: Image.Image, keep: float) -> Image.Image:
    a = np.array(img).astype(np.float32)
    a[..., 2] *= keep
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))

def _glare(img: Image.Image, box, fill: int, blur: int) -> Image.Image:
    img = img.copy()
    ov = Image.new("L", img.size, 0)
    d = ImageDraw.Draw(ov)
    w, h = img.size
    d.ellipse([box[0]*w, box[1]*h, box[2]*w, box[3]*h], fill=fill)
    ov = ov.filter(ImageFilter.GaussianBlur(blur))
    white = Image.new("RGB", img.size, (255, 252, 240))
    return Image.composite(white, img, ov)

def glare(img):          # killer: hotspot centered ON the TR anchor
    return _glare(img, (0.55, -0.15, 1.25, 0.55), 110, 60)

def glare_corner(img):   # realistic: bottom-left hotspot, anchors keep <20% bleed.
    # Magenta is the vulnerable anchor: 45% blue-cut alone shifts it to hue
    # ~163.5, only 1.5 inside the 135-165 band, so glare on TR kills it.
    # Yellow/red hue is stable under white bleed + blue-cut.
    return _glare(img, (-0.35, 0.62, 0.38, 1.30), 90, 55)

def warm_shift(img: Image.Image) -> Image.Image:       # night-light style
    a = np.array(img).astype(np.float32)
    a[..., 0] = np.clip(a[..., 0] * 1.12, 0, 255)
    a[..., 2] = np.clip(a[..., 2] * 0.62, 0, 255)
    return Image.fromarray(a.astype(np.uint8))

cases = []
# mild: resize -> GaussianBlur(1) -> +/-14 noise  (methodology baseline)
for i, px in enumerate((960, 700, 500, 600)):
    im = resized(px).filter(ImageFilter.GaussianBlur(1.5 if px == 600 else 1))
    im = Image.fromarray(noise(np.array(im), 14, 100 + i))
    cases.append(save(im, f"mild_{px}", f"resize {px}px, blur(1), noise +/-14"))
# scene rotations (anchors stay inside frame; crop after rotate)
for i, ang in enumerate((-12.0, -5.0, 6.0, 14.0)):
    im = scene_rotate(ang)
    im = Image.fromarray(noise(np.array(im), 10, 200 + i))
    cases.append(save(im, f"rot_{i}", f"scene rotate {ang:+.0f} deg on dark canvas, crop, noise +/-10"))
# hard case: 500px grid in 960x720 frame, 3 deg rotation, corner glare, 45% blue-cut
hard = scene_rotate(3.0, 500).resize((960, 720), Image.LANCZOS)
hard = glare_corner(hard)
hard = blue_cut(hard, 0.55)
hard = Image.fromarray(noise(np.array(hard), 14, 300))
cases.append(save(hard, "hard_case", "500px grid in 960x720, 3deg, corner glare, 45% blue-cut, noise"))
# killer glare control: hotspot centered ON the TR anchor -> decode must fail
# (documents the physical limit; live scanner recovers via 9-frame vote on move)
kill = scene_rotate(3.0, 500).resize((960, 720), Image.LANCZOS)
kill = glare(kill)
kill = blue_cut(kill, 0.55)
kill = Image.fromarray(noise(np.array(kill), 14, 301))
kc = save(kill, "glare_kill", "CONTROL: 43% glare on TR anchor -> expect decode null")
kc["expect_null"] = True
cases.append(kc)
# heavy blur + noise
hb = resized(700).filter(ImageFilter.GaussianBlur(2))
hb = Image.fromarray(noise(np.array(hb), 25, 400))
cases.append(save(hb, "heavy_blur", "700px, blur(2), noise +/-25"))
# tiny 250px floor
tiny = resized(250).filter(ImageFilter.GaussianBlur(0.6))
cases.append(save(tiny, "tiny_250", "250px floor, light blur"))
# night-light warm shift + blue cut
nl = warm_shift(resized(700).filter(ImageFilter.GaussianBlur(1)))
nl = Image.fromarray(noise(np.array(nl), 12, 500))
cases.append(save(nl, "night_light", "warm shift + 38% blue cut (night-light sim)"))

meta = {
    "format": "SV-0005 inlay 96x96, QR " + QR_TARGET,
    "payload": PAYLOAD,
    "frame_bits": layout.frame_bits,
    "expect_bits_hex": bits_hex(bits[: layout.frame_bits]),
    "authority_pubkey": pubkey_hex(sk),
    "cases": cases,
}
(OUT / "gauntlet_meta.json").write_text(json.dumps(meta, indent=2))
print(f"wrote {len(cases)} gauntlet frames -> {OUT}")
