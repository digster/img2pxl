"""Outline: thin darker border around contiguous color regions.

Different from EdgesStage. Edges uses gradient magnitude on the luminance
channel and flags anywhere brightness changes. Outline specifically marks
pixels that share their color with one or more neighbors *of a different
color* — i.e. boundaries between flat color regions, which is what gives
classic sprite art its "drawn" feel.

Algorithm:

1. For each pixel, compare to its four-connected neighbors (up/down/left/
   right).
2. If any neighbor has a different RGB triplet, this pixel sits on a
   region boundary.
3. Darken those pixels by a configurable factor.

We do the comparison with array shifts rather than a per-pixel Python loop,
which keeps this fast even at preview size.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from img2pxl.core.stages.base import Stage


class OutlineStage(Stage):
    name = "outline"

    @classmethod
    def default_params(cls) -> dict[str, Any]:
        return {
            # Multiplier on the boundary pixels' color. 0 = pure black,
            # 1 = no change. Typical pleasing values are 0.3..0.6.
            "darken": 0.5,
        }

    def apply(self, image: Image.Image) -> Image.Image:
        darken = float(self.params.get("darken", 0.5))

        rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8)
        rgb = rgba[..., :3]
        h, w, _ = rgb.shape

        # Pack each RGB triplet into a single uint32 so we can compare
        # whole pixels with a scalar equality check.
        packed = (
            rgb[..., 0].astype(np.uint32) << 16
            | rgb[..., 1].astype(np.uint32) << 8
            | rgb[..., 2].astype(np.uint32)
        )

        # boundary[y, x] is True if any 4-connected neighbor differs.
        boundary = np.zeros((h, w), dtype=bool)
        if h > 1:
            boundary[:-1] |= packed[:-1] != packed[1:]  # differs from below
            boundary[1:]  |= packed[1:]  != packed[:-1]  # differs from above
        if w > 1:
            boundary[:, :-1] |= packed[:, :-1] != packed[:, 1:]  # differs from right
            boundary[:, 1:]  |= packed[:, 1:]  != packed[:, :-1]  # differs from left

        out = rgb.astype(np.float32)
        out[boundary] *= darken
        out = np.clip(out, 0, 255).astype(np.uint8)

        if image.mode == "RGBA":
            return Image.fromarray(np.dstack([out, rgba[..., 3]]), mode="RGBA")
        return Image.fromarray(out, mode="RGB")
