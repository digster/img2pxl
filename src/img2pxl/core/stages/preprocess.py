"""Preprocess: sharpen + saturation + contrast tweaks before downscaling.

These adjustments are deliberately *not* applied as a post-processing pass
after the downscale, because their effect on a tiny 64×64 image is too
coarse to be useful. Doing them on the full-resolution input means each
slider movement actually does something meaningful at the pixel-art scale.
"""

from __future__ import annotations

from typing import Any

from PIL import Image, ImageEnhance, ImageFilter

from img2pxl.core.stages.base import Stage


class PreprocessStage(Stage):
    name = "preprocess"

    @classmethod
    def default_params(cls) -> dict[str, Any]:
        return {
            # Multiplier (1.0 = unchanged). Above 1.0 boosts the property,
            # below 1.0 reduces it. We keep ranges modest so the GUI sliders
            # have a sensible default span (0.0 .. 2.0).
            "saturation": 1.0,
            "contrast":   1.0,
            # 0.0 disables the sharpen pass; positive values increase
            # sharpening strength. Implemented via Pillow's UnsharpMask.
            "sharpen":    0.0,
        }

    def apply(self, image: Image.Image) -> Image.Image:
        img = image
        sat = float(self.params.get("saturation", 1.0))
        con = float(self.params.get("contrast", 1.0))
        sharp = float(self.params.get("sharpen", 0.0))

        # Pillow's ImageEnhance returns new images on each enhance() call,
        # so chaining these is allocation-safe.
        if sat != 1.0:
            img = ImageEnhance.Color(img).enhance(sat)
        if con != 1.0:
            img = ImageEnhance.Contrast(img).enhance(con)
        if sharp > 0.0:
            # UnsharpMask(radius, percent, threshold). We map our 0..2 range
            # to percent 0..200; radius and threshold are kept at the
            # defaults that look good on most photos.
            img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=int(sharp * 100), threshold=3))
        return img
