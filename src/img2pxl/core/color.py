"""Color math helpers.

Two jobs:

1. Convert between **sRGB** (what Pillow gives us) and **linear light** so we
   can do gamma-correct averaging during the downscale step. Averaging in
   sRGB darkens mid-tones because sRGB is a non-linear encoding of physical
   light intensity; averaging in linear light is physically correct and
   matches what your eye expects.

2. Convert between **sRGB** and **CIE LAB** for perceptual color distance
   when snapping pixels to a fixed palette. Euclidean distance in RGB does
   not match how humans see color difference; in LAB it is a much better
   approximation (this metric is called ΔE76).

All functions are vectorized over numpy arrays of any shape — pass a single
RGB triplet, a flat list of pixels, or a full H×W×3 image; the trailing axis
just needs to be size 3.
"""

from __future__ import annotations

import numpy as np

# ---------------------------------------------------------------------------
# sRGB <-> linear light
#
# The sRGB transfer function is piecewise: a linear segment near black plus
# a power curve above ~0.04045. Using a single `pow(2.2)` approximation is
# common but causes visible banding in dark regions; the piecewise form is
# essentially free in numpy and gets it right.
# ---------------------------------------------------------------------------

_SRGB_LINEAR_THRESHOLD = 0.04045
_SRGB_GAMMA_THRESHOLD = 0.0031308


def srgb_to_linear(srgb: np.ndarray) -> np.ndarray:
    """Decode an sRGB array (values in [0, 1]) to linear light.

    Accepts any shape with a trailing channel axis. The returned array has
    the same shape and dtype float32.
    """
    s = np.asarray(srgb, dtype=np.float32)
    # np.where evaluates both branches, but for arrays this size the cost is
    # negligible compared to a Python loop.
    return np.where(
        s <= _SRGB_LINEAR_THRESHOLD,
        s / 12.92,
        ((s + 0.055) / 1.055) ** 2.4,
    ).astype(np.float32)


def linear_to_srgb(linear: np.ndarray) -> np.ndarray:
    """Encode linear-light values (in [0, 1]) back to sRGB."""
    l = np.asarray(linear, dtype=np.float32)
    return np.where(
        l <= _SRGB_GAMMA_THRESHOLD,
        l * 12.92,
        1.055 * (l ** (1.0 / 2.4)) - 0.055,
    ).astype(np.float32)


# ---------------------------------------------------------------------------
# sRGB <-> CIE LAB (D65 reference white)
#
# We go via the linear-RGB and XYZ intermediates. The matrix below is the
# standard sRGB->XYZ transform under D65; XYZ->LAB uses the CIE f() function
# with the D65 white point (Xn, Yn, Zn) = (0.95047, 1.0, 1.08883).
# ---------------------------------------------------------------------------

_SRGB_TO_XYZ_D65 = np.array(
    [
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ],
    dtype=np.float32,
)

_D65_WHITE = np.array([0.95047, 1.00000, 1.08883], dtype=np.float32)


def _xyz_lab_f(t: np.ndarray) -> np.ndarray:
    # The CIE f() function clamps small values to a linear ramp to keep the
    # L* axis well-defined near black.
    delta = 6.0 / 29.0
    return np.where(t > delta**3, np.cbrt(t), t / (3 * delta**2) + 4.0 / 29.0)


def srgb_to_lab(srgb: np.ndarray) -> np.ndarray:
    """Convert an sRGB array (values in [0, 1]) to CIE LAB (D65).

    Trailing axis must be size 3. Returns float32 with the same shape. L is
    in [0, 100]; a and b are roughly in [-128, 128] but unbounded in
    principle.
    """
    linear = srgb_to_linear(srgb)
    # Matrix multiply over the trailing axis. einsum keeps the leading shape.
    xyz = np.einsum("...c,kc->...k", linear, _SRGB_TO_XYZ_D65)
    f = _xyz_lab_f(xyz / _D65_WHITE)
    L = 116.0 * f[..., 1] - 16.0
    a = 500.0 * (f[..., 0] - f[..., 1])
    b = 200.0 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1).astype(np.float32)


# ---------------------------------------------------------------------------
# Convenience: convert a uint8 RGB image to LAB, and back if needed.
# ---------------------------------------------------------------------------


def rgb_uint8_to_lab(rgb_u8: np.ndarray) -> np.ndarray:
    """Convert a uint8 RGB image/array to LAB. Drops alpha if present."""
    rgb = rgb_u8[..., :3].astype(np.float32) / 255.0
    return srgb_to_lab(rgb)


def lab_distance(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """ΔE76 — Euclidean distance in LAB. Vectorized over leading axes."""
    diff = a - b
    return np.sqrt(np.sum(diff * diff, axis=-1))
