"""Diagnostic: reproduce the user's phone-scan failure ('searching for code').

Chain: bare inlay PNG -> Telegram photo compression (JPEG q82) -> 'monitor'
screen render -> camera scene (dark surround, rotation, blur, noise, glare,
dimming) at several code sizes -> downscale to 960x540 like scanner.js ->
RGBA fixtures for the shipping docs/js/decoder.js.
"""
from __future__ import annotations
import json, os, sys, tempfile
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

REPO = Path(__file__).resolve().parents[2]
OUT = Path(os.environ.get("SV_PHONE_SIM_DIR", Path(tempfile.gettempdir()) / "sv_phone_sim"))
OUT.mkdir(parents=True, exist_ok=True)
SRC = REPO / "poc/stickers/sv0005-phoneqa-1226-inlay-bare.png"

orig = Image.open(SRC).convert("RGB")  # 1152x1152

# --- stage 1: Telegram photo delivery simulation
tg_path = OUT / "telegram_q82.jpg"
orig.save(tg_path, "JPEG", quality=82)
tg = Image.open(tg_path).convert("RGB")
print(f"telegram-compressed: {tg.size}")

def scene(code: Image.Image, size: int, angle: float = 2.0, dim: float = 0.92,
          blur: float = 0.9, noise_amp: int = 8, glare: bool = True,
          quiet: int = 0) -> Image.Image:
    c = code.resize((size, size), Image.LANCZOS)
    if quiet:
        # white quiet border around the code (image-viewer / white page look)
        q = quiet
        pad = Image.new("RGB", (size + 2 * q, size + 2 * q), (255, 255, 255))
        pad.paste(c, (q, q))
        c = pad
        size = size + 2 * q
    a = (np.array(c).astype(np.float32) * dim).clip(0, 255).astype(np.uint8)
    c = Image.fromarray(a)
    canvas = Image.new("RGB", (1600, 1200), (28, 28, 34))
    canvas.paste(c, ((1600 - size) // 2, (1200 - size) // 2))
    canvas = canvas.rotate(angle, resample=Image.BICUBIC)
    # crop a 1280x720 camera frame around center
    cam = canvas.crop((160, 240, 1440, 960))
    if blur:
        cam = cam.filter(ImageFilter.GaussianBlur(blur))
    arr = np.array(cam).astype(np.int16)
    rng = np.random.default_rng(5)
    arr += rng.integers(-noise_amp, noise_amp + 1, arr.shape[:2] + (1,), dtype=np.int16)
    cam = Image.fromarray(arr.clip(0, 255).astype(np.uint8))
    if glare:
        ov = Image.new("L", cam.size, 0)
        d = ImageDraw.Draw(ov)
        d.ellipse([60, 430, 420, 690], fill=70)
        ov = ov.filter(ImageFilter.GaussianBlur(40))
        white = Image.new("RGB", cam.size, (255, 255, 255))
        cam = Image.composite(white, cam, ov)
    # scanner.js downscales video to <=960 wide
    return cam.resize((960, 540), Image.LANCZOS)

cases = []
for size in (150, 250, 400, 600, 800):
    img = scene(tg, size)
    a = np.array(img.convert("RGB"))
    alpha = np.full((*a.shape[:2], 1), 255, np.uint8)
    name = f"tg_scene_{size}px"
    (OUT / f"{name}.rgba").write_bytes(np.concatenate([a, alpha], axis=2).tobytes())
    cases.append({"file": f"{name}.rgba", "width": a.shape[1], "height": a.shape[0],
                  "note": f"telegram jpeg, code {size}px in 1280x720 scene, 960x540 scanner canvas"})

# quiet-zone variants (white border as an image viewer / white page would show)
for size in (250, 400):
    img = scene(tg, size, quiet=max(12, size // 8))
    a = np.array(img.convert("RGB"))
    alpha = np.full((*a.shape[:2], 1), 255, np.uint8)
    name = f"tg_scene_{size}px_whitequiet"
    (OUT / f"{name}.rgba").write_bytes(np.concatenate([a, alpha], axis=2).tobytes())
    cases.append({"file": f"{name}.rgba", "width": a.shape[1], "height": a.shape[0],
                  "note": f"telegram jpeg, code {size}px + white quiet border, dark surround"})

# control: no Telegram compression, clean-ish 600px
img = scene(orig, 600, blur=0.4, noise_amp=4, glare=False)
a = np.array(img.convert("RGB"))
alpha = np.full((*a.shape[:2], 1), 255, np.uint8)
(OUT / "png_scene_600px.rgba").write_bytes(np.concatenate([a, alpha], axis=2).tobytes())
cases.append({"file": "png_scene_600px.rgba", "width": a.shape[1], "height": a.shape[0],
              "note": "original png (no telegram compression), 600px, no glare"})

# control: the telegram JPEG itself, full frame (upload path, not camera)
a = np.array(tg)
alpha = np.full((*a.shape[:2], 1), 255, np.uint8)
(OUT / "tg_direct.rgba").write_bytes(np.concatenate([a, alpha], axis=2).tobytes())
cases.append({"file": "tg_direct.rgba", "width": a.shape[1], "height": a.shape[0],
              "note": "telegram jpeg direct (screenshot-upload path)"})

(OUT / "meta.json").write_text(json.dumps({"cases": cases}, indent=1))
print(f"wrote {len(cases)} fixtures to {OUT}")
