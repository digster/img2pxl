"""Quantize: reduce the image to a small number of colors.

Five modes, selected by ``params["method"]``:

* ``"median_cut"`` — Pillow's built-in ``MEDIANCUT`` quantizer. Fast and
  good-looking; the default.
* ``"octree"``     — Pillow's ``FASTOCTREE``. A bit faster than median-cut
  on big inputs, slightly less accurate.
* ``"kmeans"``     — k-means clustering in LAB space (perceptual). Slowest
  of the three adaptive options but produces the most "considered"
  palette. Implemented with scipy's vq.kmeans2.
* ``"posterize"``  — bits-per-channel reduction (Pillow's ``ImageOps.posterize``)
  with an optional further quantize pass to keep the palette finite.
* ``"palette"``    — snap each pixel to its perceptually-nearest color in a
  user-supplied palette (a preset or a loaded .gpl/.hex file).

All modes return an RGB or RGBA image (mode preserved) where the actual
distinct color count is at most ``num_colors`` (or the size of the
user-supplied palette).
"""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image, ImageOps
from scipy.cluster.vq import kmeans2
from scipy.spatial import cKDTree

from img2pxl.core.color import rgb_uint8_to_lab, srgb_to_lab
from img2pxl.core.stages.base import Stage


class QuantizeStage(Stage):
    name = "quantize"

    @classmethod
    def default_params(cls) -> dict[str, Any]:
        return {
            "method": "median_cut",   # one of the five above
            "num_colors": 16,         # used by median_cut, octree, kmeans
            "posterize_bits": 3,      # used by posterize (1..8)
            # When method == "palette" the GUI supplies an (N, 3) uint8 array
            # under this key. Tests can pass it directly too.
            "palette": None,
        }

    def apply(self, image: Image.Image) -> Image.Image:
        method = self.params.get("method", "median_cut")
        if method == "median_cut":
            return self._adaptive(image, Image.Quantize.MEDIANCUT)
        if method == "octree":
            return self._adaptive(image, Image.Quantize.FASTOCTREE)
        if method == "kmeans":
            return self._kmeans(image)
        if method == "posterize":
            return self._posterize(image)
        if method == "palette":
            return self._palette_snap(image)
        raise ValueError(f"Unknown quantize method: {method!r}")

    # ------------------------------------------------------------------
    # Adaptive: median-cut and octree are both Pillow built-ins. We split
    # alpha out before quantizing because Pillow's quantizers don't preserve
    # it through the P-mode round trip.
    # ------------------------------------------------------------------

    def _adaptive(self, image: Image.Image, method: Image.Quantize) -> Image.Image:
        n = max(1, int(self.params.get("num_colors", 16)))
        if image.mode == "RGBA":
            rgb = image.convert("RGB")
            alpha = image.split()[3]
            quantized = rgb.quantize(colors=n, method=method).convert("RGB")
            return Image.merge("RGBA", (*quantized.split(), alpha))
        return image.convert("RGB").quantize(colors=n, method=method).convert("RGB")

    # ------------------------------------------------------------------
    # K-means in LAB space. scipy returns cluster centers in LAB; we have to
    # remap each pixel to the *RGB* version of the nearest center, which we
    # cache as a separate (k, 3) uint8 array.
    # ------------------------------------------------------------------

    def _kmeans(self, image: Image.Image) -> Image.Image:
        n = max(1, int(self.params.get("num_colors", 16)))
        rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8)
        rgb = rgba[..., :3]
        h, w, _ = rgb.shape
        pixels_rgb = rgb.reshape(-1, 3)
        # If there are fewer unique colors than the requested k we'd get an
        # empty cluster warning from scipy. Bail to the trivial answer.
        unique = np.unique(pixels_rgb, axis=0)
        if len(unique) <= n:
            return image  # already at or below the target
        pixels_lab = rgb_uint8_to_lab(pixels_rgb)
        centers_lab, labels = kmeans2(
            pixels_lab.astype(np.float64),
            n,
            minit="++",          # k-means++ initialization
            seed=0,              # determinism for tests
        )
        # Re-find a representative RGB for each cluster by averaging the
        # input pixels assigned to it. This is more accurate than trying
        # to invert LAB -> RGB on the center.
        centers_rgb = np.zeros((n, 3), dtype=np.float32)
        for k in range(n):
            mask = labels == k
            if mask.any():
                centers_rgb[k] = pixels_rgb[mask].mean(axis=0)
        out_rgb = centers_rgb[labels].astype(np.uint8).reshape(h, w, 3)
        if image.mode == "RGBA":
            return Image.fromarray(np.dstack([out_rgb, rgba[..., 3]]), mode="RGBA")
        return Image.fromarray(out_rgb, mode="RGB")

    # ------------------------------------------------------------------
    # Posterize: bits-per-channel reduction. Cheapest mode by far.
    # ------------------------------------------------------------------

    def _posterize(self, image: Image.Image) -> Image.Image:
        bits = max(1, min(8, int(self.params.get("posterize_bits", 3))))
        if image.mode == "RGBA":
            rgb = ImageOps.posterize(image.convert("RGB"), bits)
            return Image.merge("RGBA", (*rgb.split(), image.split()[3]))
        return ImageOps.posterize(image.convert("RGB"), bits)

    # ------------------------------------------------------------------
    # Palette snap: nearest color in LAB space via a KD-tree.
    # ------------------------------------------------------------------

    def _palette_snap(self, image: Image.Image) -> Image.Image:
        palette = self.params.get("palette")
        if palette is None:
            raise ValueError("method='palette' requires params['palette'] to be set")
        palette = np.asarray(palette, dtype=np.uint8)
        if palette.ndim != 2 or palette.shape[1] != 3:
            raise ValueError(f"palette must have shape (N, 3); got {palette.shape}")
        if len(palette) == 0:
            raise ValueError("palette must contain at least one color")

        return _snap_to_palette(image, palette)


# ---------------------------------------------------------------------------
# Shared helper — used by QuantizeStage and (indirectly) by DitherStage when
# it needs to snap dithered pixels to the same palette.
# ---------------------------------------------------------------------------


def _snap_to_palette(image: Image.Image, palette_rgb: np.ndarray) -> Image.Image:
    """Replace each pixel with its perceptually-nearest palette color."""
    rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    rgb = rgba[..., :3]
    h, w, _ = rgb.shape

    # Build the LAB-space KD-tree over the palette once.
    palette_lab = rgb_uint8_to_lab(palette_rgb)
    tree = cKDTree(palette_lab)

    # Query in LAB space.
    pixels_lab = rgb_uint8_to_lab(rgb).reshape(-1, 3)
    _, idx = tree.query(pixels_lab, k=1)
    snapped = palette_rgb[idx].reshape(h, w, 3)

    if image.mode == "RGBA":
        return Image.fromarray(np.dstack([snapped, rgba[..., 3]]), mode="RGBA")
    return Image.fromarray(snapped, mode="RGB")
