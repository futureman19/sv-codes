"""make_print_sheet.py — SV-0006 physical print QA sheet (Letter, 300 dpi).

Renders one signed mono code at 25 mm and one at 60 mm with scan
instructions. SELF-GATES per the standing rule: both codes are decoded back
through svcode.mono (clean + one degraded pass each) and the envelope
signature verified BEFORE the sheet is written.

Golden TEST-authority key + fixed nonce so svcode.org's scanner shows
"test authority — VALID" when the sheet is scanned.

Run from the poc venv:  .venv/Scripts/python.exe make_print_sheet.py
Output: %TEMP%/sv0006-print-sheet.png (print at 100% scale / "actual size")
"""
from __future__ import annotations
import os, sys, tempfile
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "poc"))
from svcode.codec import Decoder, Encoder
from svcode.crypto import key_from_hex, pubkey_hex, sha256
from svcode.envelope import Envelope
from svcode.mono import decode_mono_image, render_frame_mono

GOLDEN_KEY_HEX = sha256(b"SV-0001 golden test vector authority").hex()
NONCE = 1798100000
PAYLOAD = "SV-0006 MONO PRINT SHEET. Laser-printed SV Code: no color, no server, no camera app - just signed bytes in light and dark. svcode.org"

DPI = 300
SHEET = (int(8.5 * DPI), int(11 * DPI))       # US Letter
CELL = DPI / 25.4                              # px per mm
GRID_CELLS = 72                                # 64 grid + 2x4 quiet

sk = key_from_hex(GOLDEN_KEY_HEX)
env = Envelope(target_id=0x53564331, action=0x00FF, payload=PAYLOAD.encode(), nonce=NONCE)
env.sign(sk)
enc = Encoder(env.serialize())
assert enc.static, f"payload too long for static frame (K={enc.k})"
seed, bits = enc.frame_bits(0)
print(f"envelope {len(env.serialize())}B, K={enc.k}, seed={seed}, authority {pubkey_hex(sk)[:16]}…")

def code_at_mm(mm: float) -> Image.Image:
    """Render the mono code at an exact physical size (300 dpi)."""
    px = int(round(mm * CELL))
    scale = max(2, px // GRID_CELLS)
    img = render_frame_mono(bits, scale=scale)
    return img.resize((px, px), Image.Resampling.LANCZOS)

# ---- self-gates: decode both sizes back, clean + degraded
def bgr(img: Image.Image) -> np.ndarray:
    import cv2
    return cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)

def gate(name: str, img: Image.Image, degrade=None) -> None:
    probe = img if degrade is None else degrade(img)
    got = decode_mono_image(bgr(probe))
    assert got == bits, f"{name}: bits differ"
    content = Decoder().feed_bits(got)
    assert content is not None, f"{name}: stream did not solve"
    parsed = Envelope.parse(content)
    assert parsed.verify(sk.verifying_key), f"{name}: signature invalid"
    print(f"PASS  {name}: bit-exact + SIGNATURE VALID")

def blur_noise(img: Image.Image) -> Image.Image:
    out = img.filter(ImageFilter.GaussianBlur(1.2))
    a = np.array(out).astype(np.int16)
    rng = np.random.default_rng(17)
    a += rng.integers(-16, 17, a.shape[:2] + (1,), dtype=np.int16)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))

small = code_at_mm(25)
big = code_at_mm(60)
gate("25mm clean", small)
gate("25mm blur+noise", small, blur_noise)
gate("60mm clean", big)
gate("60mm blur+noise", big, blur_noise)

# ---- compose the sheet
sheet = Image.new("RGB", SHEET, (255, 255, 255))
d = ImageDraw.Draw(sheet)
F = "C:/Windows/Fonts/arial.ttf"
FB = "C:/Windows/Fonts/arialbd.ttf"
title = ImageFont.truetype(FB, 96)
sub = ImageFont.truetype(F, 52)
label = ImageFont.truetype(FB, 64)
body = ImageFont.truetype(F, 46)

def center_text(y: int, text: str, font) -> int:
    bb = d.textbbox((0, 0), text, font=font)
    w = bb[2] - bb[0]
    assert w < SHEET[0] - 200, f"text overflows sheet: {text[:40]}"
    d.text(((SHEET[0] - w) // 2, y), text, font=font, fill=(0, 0, 0))
    return int(y + (bb[3] - bb[1]) + 40)

y = 140
y = center_text(y, "SV-0006 MONO PRINT PROFILE", title)
y = center_text(y, "signed Bitcoin-machine payloads that survive a laser printer", sub) + 40
for img, name, note in ((big, "60 mm", "primary QA target"), (small, "25 mm", "minimum-size stress")):
    x = (SHEET[0] - img.width) // 2
    assert y + img.height + 160 < SHEET[1], "sheet overflow"
    sheet.paste(img, (x, y))
    y += img.height + 24
    y = center_text(y, f"{name}  ·  {note}", label) + 30
y += 20
for line in [
    "How to QA: print this page at ACTUAL SIZE (100% scale, no fit-to-page).",
    "Open svcode.org on your phone, Start camera, and point it at a code.",
    "Fit the WHOLE code in frame, about 1/3 of screen width, hold steady.",
    "Expected: grid found -> decoded -> test authority -> SIGNATURE VALID.",
    "The 25 mm code is the stress case: if it reads, the profile is print-proof.",
]:
    y = center_text(y, line, body)
y = center_text(y + 30, f"payload: {len(env.serialize())}B envelope, K={enc.k}, sha256-verified secp256k1 signature", sub)

OUT = Path(os.environ.get("SV_PRINT_SHEET",
          Path(tempfile.gettempdir()) / "sv0006-print-sheet.png"))
sheet.save(OUT, dpi=(DPI, DPI))
print(f"all gates passed — wrote {OUT} ({SHEET[0]}x{SHEET[1]} @ {DPI}dpi)")
