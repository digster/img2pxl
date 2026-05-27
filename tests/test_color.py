"""Tests for img2pxl.core.color."""

from __future__ import annotations

import numpy as np

from img2pxl.core.color import (
    lab_distance,
    linear_to_srgb,
    rgb_uint8_to_lab,
    srgb_to_lab,
    srgb_to_linear,
)


def test_srgb_linear_roundtrip_is_identity():
    # If decoding and re-encoding doesn't recover the original, every
    # downstream gamma-correct operation is silently broken.
    srgb = np.linspace(0.0, 1.0, 256, dtype=np.float32)
    back = linear_to_srgb(srgb_to_linear(srgb))
    assert np.allclose(srgb, back, atol=1e-4)


def test_srgb_to_linear_mid_gray_is_darker_than_naive():
    # The whole point of gamma-correct workflows: sRGB 0.5 is *not* linear 0.5.
    # We expect it to be roughly 0.21 in linear light.
    out = srgb_to_linear(np.array([0.5], dtype=np.float32))
    assert 0.20 < float(out[0]) < 0.22


def test_srgb_to_lab_known_values():
    # Spot-check black/white/red against published reference values.
    black = srgb_to_lab(np.array([[0.0, 0.0, 0.0]], dtype=np.float32))[0]
    white = srgb_to_lab(np.array([[1.0, 1.0, 1.0]], dtype=np.float32))[0]
    red = srgb_to_lab(np.array([[1.0, 0.0, 0.0]], dtype=np.float32))[0]

    assert np.allclose(black, [0.0, 0.0, 0.0], atol=0.01)
    assert np.allclose(white, [100.0, 0.0, 0.0], atol=0.5)
    # Pure red in LAB is roughly L=53, a=80, b=67 (D65). Loose tolerances
    # because LAB conversions vary slightly between implementations.
    assert abs(red[0] - 53.0) < 2.0
    assert red[1] > 60.0
    assert red[2] > 50.0


def test_rgb_uint8_to_lab_shape_and_dtype():
    img = np.zeros((4, 5, 3), dtype=np.uint8)
    out = rgb_uint8_to_lab(img)
    assert out.shape == (4, 5, 3)
    assert out.dtype == np.float32


def test_lab_distance_is_nonnegative_and_symmetric():
    rng = np.random.default_rng(0)
    a = rng.uniform(0, 100, size=(10, 3)).astype(np.float32)
    b = rng.uniform(0, 100, size=(10, 3)).astype(np.float32)
    d_ab = lab_distance(a, b)
    d_ba = lab_distance(b, a)
    assert np.all(d_ab >= 0)
    assert np.allclose(d_ab, d_ba)
