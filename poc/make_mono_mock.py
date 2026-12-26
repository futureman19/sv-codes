"""SV-0006 mono print profile prototype generator (self-gated).

Renders a signed BMP envelope as a mono code, then GATES its own output:
decodes the clean render plus distorted variants (rotation, perspective,
blur+noise, downscale) and verifies bit-exactness + envelope signature
before writing anything. Sample output lands in the profile scratch dir.

Usage:
  cd poc && .venv/Scripts/python.exe make_mono_mock.py [--message TEXT] [--scale 10]
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import cv2
import numpy as np

from svcode.codec import Decoder, Encoder
from svcode.crypto import generate_key, pubkey_hex
from svcode.envelope import Envelope
from svcode.mono import decode_mono_image, render_frame_mono

SCRATCH = Path(os.environ.get("TMPDIR", ".")) / "sv0006-mono"


def _bgr(img) -> np.ndarray:
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)


def _variants(src: np.ndarray) -> dict[str, np.ndarray]:
    h, w = src.shape[:2]
    out = {"clean": src}
    out["rot90"] = np.ascontiguousarray(np.rot90(src, 1))
    out["rot180"] = np.ascontiguousarray(np.rot90(src, 2))
    m = cv2.getRotationMatrix2D((w / 2, h / 2), 12, 0.92)
    out["tilt12"] = cv2.warpAffine(src, m, (w, h), borderValue=(255, 255, 255))
    d = 0.09
    pm = cv2.getPerspectiveTransform(
        np.float32([[0, 0], [w, 0], [w, h], [0, h]]),
        np.float32([[w * d * 0.5, h * d], [w * (1 - d), h * d * 0.3],
                    [w * (1 - d * 0.4), h * (1 - d)], [w * d, h * (1 - d * 0.6)]]),
    )
    out["persp"] = cv2.warpPerspective(src, pm, (w, h), borderValue=(255, 255, 255))
    blurred = cv2.GaussianBlur(src.astype(np.float64), (5, 5), 0)
    rng = np.random.default_rng(42)
    out["blur+noise"] = np.clip(blurred + rng.normal(0, 16, blurred.shape), 0, 255).astype(np.uint8)
    out["down250"] = cv2.resize(src, (250, 250), interpolation=cv2.INTER_AREA)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="SV-0006 mono prototype generator")
    ap.add_argument("--message", default="SV-0006 MONO PRINT PROFILE — laser-printable SV Code. svcode.org")
    ap.add_argument("--scale", type=int, default=10)
    args = ap.parse_args()

    sk = generate_key()
    env = Envelope(target_id=0x53564331, action=0x00FF, payload=args.message.encode("utf-8"))
    env.sign(sk)
    enc = Encoder(env.serialize())
    if not enc.static:
        raise SystemExit(f"message too long for one static frame (K={enc.k})")
    seed, bits = enc.frame_bits(0)

    print(f"authority pubkey : {pubkey_hex(sk)}")
    print(f"envelope bytes   : {len(env.serialize())}  (K={enc.k}, seed={seed}, STATIC)")

    img = render_frame_mono(bits, scale=args.scale)
    src = _bgr(img)

    # ---- self-gates: every variant must decode bit-exact + signature-verify
    failures = 0
    for name, variant in _variants(src).items():
        try:
            got = decode_mono_image(variant)
            if got != bits:
                print(f"FAIL  {name}: bits differ")
                failures += 1
                continue
            content = Decoder().feed_bits(got)
            if content is None or not Envelope.parse(content).verify(sk.verifying_key):
                print(f"FAIL  {name}: solve/signature")
                failures += 1
                continue
            print(f"PASS  {name}: bit-exact + SIGNATURE VALID")
        except Exception as e:  # noqa: BLE001
            print(f"FAIL  {name}: {e}")
            failures += 1
    if failures:
        raise SystemExit(f"{failures} gate(s) failed — nothing written")

    SCRATCH.mkdir(parents=True, exist_ok=True)
    out_png = SCRATCH / "sv0006-mono-sample.png"
    img.save(out_png)
    print(f"all gates passed — wrote {out_png}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
