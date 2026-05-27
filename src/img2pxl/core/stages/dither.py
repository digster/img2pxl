"""Dither: distribute quantization error so a small palette can simulate
gradients.

Two algorithm families:

* **Floyd-Steinberg** — error diffusion. The classic for a reason: it gives
  natural-looking results on photographs. We use Pillow's C-level
  implementation (mode-``P`` conversion with ``dither=FLOYDSTEINBERG``)
  which is fast and accurate. The palette is built from the *current*
  colors in the image, so this stage should run *after* QuantizeStage when
  you want a controlled palette.
* **Bayer** — ordered dithering with a fixed threshold matrix. Each pixel's
  channel value is offset by a deterministic amount based on its
  ``(x, y) mod N`` position, then snapped to the nearest palette color.
  Gives the characteristic crosshatch look of early Mac / GameBoy graphics.
  We support 2×2, 4×4, and 8×8 matrices.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from img2pxl.core.stages.base import Stage
from img2pxl.core.stages.quantize import _snap_to_palette


# Bayer threshold matrices, normalized to [0, 1) (so the +0.5 offset that
# centers them around 0 is handled in apply()).
_BAYER_2 = np.array([[0, 2], [3, 1]], dtype=np.float32) / 4.0
_BAYER_4 = np.array(
    [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=np.float32
) / 16.0
_BAYER_8 = (
    np.array(
        [
            [0, 32, 8, 40, 2, 34, 10, 42],
            [48, 16, 56, 24, 50, 18, 58, 26],
            [12, 44, 4, 36, 14, 46, 6, 38],
            [60, 28, 52, 20, 62, 30, 54, 22],
            [3, 35, 11, 43, 1, 33, 9, 41],
            [51, 19, 59, 27, 49, 17, 57, 25],
            [15, 47, 7, 39, 13, 45, 5, 37],
            [63, 31, 55, 23, 61, 29, 53, 21],
        ],
        dtype=np.float32,
    )
    / 64.0
)

_BAYER_MATRICES = {2: _BAYER_2, 4: _BAYER_4, 8: _BAYER_8}


class DitherStage(Stage):
    name = "dither"

    @classmethod
    def default_params(cls) -> dict[str, Any]:
        return {
            # One of: "floyd_steinberg", "bayer".
            "method": "floyd_steinberg",
            # Bayer matrix size (2, 4, or 8). Ignored for floyd_steinberg.
            "bayer_size": 4,
            # Bayer strength: how strongly the threshold offsets each channel.
            # 0 = no dither, 1 = full classic strength. Ignored for FS.
            "bayer_strength": 0.5,
            # Optional explicit palette to snap to after dithering. If None
            # we use the colors already present in the image (which assumes
            # QuantizeStage has run upstream).
            "palette": None,
        }

    def apply(self, image: Image.Image) -> Image.Image:
        method = self.params.get("method", "floyd_steinberg")
        if method == "floyd_steinberg":
            return self._floyd_steinberg(image)
        if method == "bayer":
            return self._bayer(image)
        raise ValueError(f"Unknown dither method: {method!r}")

    # ------------------------------------------------------------------
    # Floyd-Steinberg. Pillow's ``convert("P", dither=FLOYDSTEINBERG)``
    # already does this — we just need to make sure it's building the right
    # palette. The easiest way is to convert via a P-mode image whose
    # palette is set to the unique colors of the input.
    # ------------------------------------------------------------------

    def _floyd_steinberg(self, image: Image.Image) -> Image.Image:
        rgb = image.convert("RGB")
        # Pillow caps adaptive palette at 256, which is plenty for any
        # pixel-art use case. We let it pick the palette from the current
        # image's colors — if QuantizeStage ran before us, those are
        # already the colors we want.
        p = rgb.convert("P", palette=Image.Palette.ADAPTIVE, colors=256, dither=Image.Dither.FLOYDSTEINBERG)
        out = p.convert("RGB")
        if image.mode == "RGBA":
            return Image.merge("RGBA", (*out.split(), image.split()[3]))
        return out

    # ------------------------------------------------------------------
    # Bayer. We tile the matrix across the image, scale into a signed
    # offset, add it to each channel, clip, and snap to a palette.
    # ------------------------------------------------------------------

    def _bayer(self, image: Image.Image) -> Image.Image:
        size = int(self.params.get("bayer_size", 4))
        if size not in _BAYER_MATRICES:
            raise ValueError(f"bayer_size must be one of {sorted(_BAYER_MATRICES)}; got {size}")
        strength = float(self.params.get("bayer_strength", 0.5))

        rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8)
        rgb = rgba[..., :3].astype(np.float32)
        h, w, _ = rgb.shape

        matrix = _BAYER_MATRICES[size]
        # Tile to image size, broadcast over channels, recenter around 0
        # (so the matrix offsets both up and down equally), scale to the
        # 0..255 channel range, and multiply by strength.
        tiled = np.tile(matrix, ((h + size - 1) // size, (w + size - 1) // size))[:h, :w]
        offset = (tiled - 0.5) * 255.0 * strength
        biased = np.clip(rgb + offset[..., None], 0.0, 255.0).astype(np.uint8)

        biased_img = Image.fromarray(biased, mode="RGB")

        # Snap to a palette. If one was supplied use it; otherwise use the
        # current unique colors as the palette (i.e. assume Quantize ran
        # upstream and we want to keep its choices).
        palette = self.params.get("palette")
        if palette is None:
            uniq = np.unique(np.asarray(image.convert("RGB")).reshape(-1, 3), axis=0)
            palette = uniq if len(uniq) > 0 else np.array([[0, 0, 0]], dtype=np.uint8)
        palette = np.asarray(palette, dtype=np.uint8)
        snapped = _snap_to_palette(biased_img, palette)

        if image.mode == "RGBA":
            snapped_arr = np.asarray(snapped.convert("RGB"))
            return Image.fromarray(np.dstack([snapped_arr, rgba[..., 3]]), mode="RGBA")
        return snapped
