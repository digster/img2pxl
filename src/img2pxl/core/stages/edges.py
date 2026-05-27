"""Edges: Sobel edge detection composited as darker pixels for a sprite look.

We compute the edge magnitude on the *current* image (i.e. after downscale
and quantize have run), then darken pixels whose magnitude exceeds a
threshold. This is much cheaper and more controllable than the alternative
of detecting edges on the full-resolution input and trying to project them
onto the small grid.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from img2pxl.core.stages.base import Stage


# Standard 3×3 Sobel kernels.
_SOBEL_X = np.array([[-1, 0, 1], [-2, 0, 2], [-1, 0, 1]], dtype=np.float32)
_SOBEL_Y = np.array([[-1, -2, -1], [0, 0, 0], [1, 2, 1]], dtype=np.float32)


def _convolve(image: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    """A tiny correlate-style convolution. Image is 2D float32, kernel 3×3.

    We use ``np.lib.stride_tricks.sliding_window_view`` to avoid pulling in
    scipy.ndimage just for one filter, and pad with edge replication so
    the output is the same size as the input.
    """
    padded = np.pad(image, 1, mode="edge")
    windows = np.lib.stride_tricks.sliding_window_view(padded, (3, 3))
    # windows has shape (H, W, 3, 3); collapse the last two axes against
    # the kernel for the convolution.
    return np.einsum("hwij,ij->hw", windows, kernel)


class EdgesStage(Stage):
    name = "edges"

    @classmethod
    def default_params(cls) -> dict[str, Any]:
        return {
            # Magnitude above this fraction of the maximum is considered an
            # edge. Range 0..1; lower values produce more detected edges.
            "threshold": 0.25,
            # Multiplier applied to the original color at edge pixels.
            # 0.0 = pure black edges, 1.0 = no darkening at all.
            "darken": 0.4,
        }

    def apply(self, image: Image.Image) -> Image.Image:
        threshold = float(self.params.get("threshold", 0.25))
        darken = float(self.params.get("darken", 0.4))

        rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8)
        rgb = rgba[..., :3]

        # Sobel works best on luminance, not on per-channel RGB. Build the
        # standard Y' approximation.
        gray = (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]).astype(np.float32)
        gx = _convolve(gray, _SOBEL_X)
        gy = _convolve(gray, _SOBEL_Y)
        magnitude = np.sqrt(gx * gx + gy * gy)
        peak = magnitude.max()
        if peak <= 0:
            return image.copy()  # uniform image, nothing to do
        mask = (magnitude / peak) > threshold  # boolean H×W

        out = rgb.astype(np.float32)
        out[mask] *= darken
        out = np.clip(out, 0, 255).astype(np.uint8)

        if image.mode == "RGBA":
            return Image.fromarray(np.dstack([out, rgba[..., 3]]), mode="RGBA")
        return Image.fromarray(out, mode="RGB")
