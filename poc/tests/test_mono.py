"""SV-0006 mono print profile tests: render -> degraded -> decode roundtrips.

Gate battery (prototype stage): clean, 90/180/270 rotations, in-plane
rotation, perspective warp, blur+noise, 250px downscale, and rejection of
SV-0001 chromatic codes + pure noise.
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from svcode.codec import Decoder, Encoder
from svcode.crypto import generate_key
from svcode.envelope import Envelope
from svcode.frame import pack_frame, unpack_frame
from svcode.mono import MonoDecodeError, decode_mono_image, render_frame_mono
from svcode.render import render_frame


@pytest.fixture(scope="module")
def signed_frame():
    sk = generate_key()
    env = Envelope(target_id=0x53564331, action=0x00FF, payload=b"SV-0006 MONO PRINT PROFILE PROTOTYPE")
    env.sign(sk)
    enc = Encoder(env.serialize())
    assert enc.static, "prototype message must fit a static frame"
    seed, bits = enc.frame_bits(0)
    return sk, env, bits


def _bgr(img) -> np.ndarray:
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)


def _assert_content(bits_decoded, bits_expected, sk, env):
    assert bits_decoded == bits_expected, "bit-exact roundtrip failed"
    seed, ctype, k, symbols = unpack_frame(bits_decoded)
    content = Decoder().feed_bits(bits_decoded)
    assert content is not None, "fountain solve failed"
    got = Envelope.parse(content)
    assert got.verify(sk.verifying_key), "signature invalid"
    assert got.payload == env.payload


def test_clean_roundtrip(signed_frame):
    sk, env, bits = signed_frame
    _assert_content(decode_mono_image(_bgr(render_frame_mono(bits))), bits, sk, env)


@pytest.mark.parametrize("rot", [1, 2, 3])
def test_orthogonal_rotations(signed_frame, rot):
    sk, env, bits = signed_frame
    img = np.rot90(_bgr(render_frame_mono(bits)), k=rot)
    _assert_content(decode_mono_image(np.ascontiguousarray(img)), bits, sk, env)


def test_inplane_rotation(signed_frame):
    sk, env, bits = signed_frame
    src = _bgr(render_frame_mono(bits, scale=10))
    h, w = src.shape[:2]
    out = []
    for angle in (-15, 15):
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 0.9)
        out.append(cv2.warpAffine(src, m, (w, h), borderValue=(255, 255, 255)))
    for img in out:
        _assert_content(decode_mono_image(img), bits, sk, env)


def test_perspective_warp(signed_frame):
    sk, env, bits = signed_frame
    src = _bgr(render_frame_mono(bits, scale=10))
    h, w = src.shape[:2]
    d = 0.10
    src_pts = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst_pts = np.float32([
        [w * d * 0.5, h * d], [w * (1 - d), h * d * 0.3],
        [w * (1 - d * 0.4), h * (1 - d)], [w * d, h * (1 - d * 0.6)],
    ])
    m = cv2.getPerspectiveTransform(src_pts, dst_pts)
    img = cv2.warpPerspective(src, m, (w, h), borderValue=(255, 255, 255))
    _assert_content(decode_mono_image(img), bits, sk, env)


def test_blur_and_noise(signed_frame):
    sk, env, bits = signed_frame
    img = _bgr(render_frame_mono(bits, scale=10)).astype(np.float64)
    img = cv2.GaussianBlur(img, (5, 5), 0)
    rng = np.random.default_rng(7)
    img = np.clip(img + rng.normal(0, 18, img.shape), 0, 255).astype(np.uint8)
    _assert_content(decode_mono_image(img), bits, sk, env)


def test_downscale_250(signed_frame):
    sk, env, bits = signed_frame
    img = _bgr(render_frame_mono(bits, scale=10))
    small = cv2.resize(img, (250, 250), interpolation=cv2.INTER_AREA)
    _assert_content(decode_mono_image(small), bits, sk, env)


def test_rejects_chromatic_sv0001(signed_frame):
    _, _, bits = signed_frame
    chromatic = _bgr(render_frame(bits, scale=10))
    padded = cv2.copyMakeBorder(chromatic, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    with pytest.raises(MonoDecodeError):
        decode_mono_image(padded)


def test_rejects_noise():
    rng = np.random.default_rng(11)
    noise = rng.integers(0, 256, (400, 400, 3), dtype=np.uint8)
    with pytest.raises(MonoDecodeError):
        decode_mono_image(noise)


def test_frame_bits_unchanged(signed_frame):
    """Mono profile carries the SV-0001 frame verbatim (same packing)."""
    _, _, bits = signed_frame
    seed, ctype, k, symbols = unpack_frame(bits)
    assert pack_frame(symbols, seed, ctype, k) == bits
