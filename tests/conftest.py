"""Shared fixtures.

We build every test image in-process (no binary PNGs in git) so each
fixture's contents are obvious from this file alone and deterministic on
every platform.
"""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image


@pytest.fixture
def gradient_32() -> Image.Image:
    """A 32×32 RGB gradient — red on x, green on y, blue constant 128.

    Plenty of distinct colors so quantization actually has work to do.
    """
    x = np.linspace(0, 255, 32, dtype=np.uint8)
    y = np.linspace(0, 255, 32, dtype=np.uint8)
    r = np.tile(x, (32, 1))
    g = np.tile(y[:, None], (1, 32))
    b = np.full((32, 32), 128, dtype=np.uint8)
    return Image.fromarray(np.dstack([r, g, b]), mode="RGB")


@pytest.fixture
def checker_8() -> Image.Image:
    """An 8×8 black/white checkerboard."""
    arr = np.indices((8, 8)).sum(axis=0) % 2
    rgb = np.where(arr[..., None], 255, 0).astype(np.uint8)
    return Image.fromarray(np.repeat(rgb, 3, axis=-1), mode="RGB")


@pytest.fixture
def single_pixel() -> Image.Image:
    """1×1 image — the smallest possible input. Catches divide-by-zero etc."""
    return Image.new("RGB", (1, 1), (200, 100, 50))


@pytest.fixture
def solid_red_16() -> Image.Image:
    """16×16 single-color image. Quantize must not crash on N=1."""
    return Image.new("RGB", (16, 16), (200, 30, 30))


@pytest.fixture
def with_alpha_16() -> Image.Image:
    """16×16 RGBA image with a transparent corner — alpha should survive."""
    arr = np.full((16, 16, 4), [120, 180, 220, 255], dtype=np.uint8)
    arr[:8, :8, 3] = 0  # top-left quadrant fully transparent
    return Image.fromarray(arr, mode="RGBA")
