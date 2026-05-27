"""Downscale: reduce the input to the pixel-art grid resolution.

This is the most important stage in the whole pipeline — everything later
operates on the small image that comes out of here. Two options matter:

* **target_size**: the longer side of the downscaled image, in pixels. The
  shorter side is computed to preserve the input's aspect ratio. Typical
  values are 32, 64, 96, 128.
* **gamma_correct**: when true (the default), we decode sRGB to linear
  light, average there, and re-encode. This is physically correct and
  preserves perceived brightness. When false, we use Pillow's regular
  ``LANCZOS`` resize, which averages directly in sRGB and gives a darker,
  muddier mid-tone — a look some users actually want for the "old CRT photo"
  aesthetic, so we keep it as a toggle.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from img2pxl.core.color import linear_to_srgb, srgb_to_linear
from img2pxl.core.stages.base import Stage


class DownscaleStage(Stage):
    name = "downscale"

    @classmethod
    def default_params(cls) -> dict[str, Any]:
        return {
            "target_size":   64,    # longest side, in pixels
            "gamma_correct": True,  # decode to linear before averaging
        }

    def apply(self, image: Image.Image) -> Image.Image:
        target = int(self.params.get("target_size", 64))
        gamma = bool(self.params.get("gamma_correct", True))

        if target < 1:
            raise ValueError(f"target_size must be >= 1, got {target}")

        w, h = image.size
        # Compute the new size such that the longer side equals `target`
        # and the aspect ratio is preserved. We round to at least 1 px to
        # avoid degenerate zero-sized images for very elongated inputs.
        if w >= h:
            new_w = target
            new_h = max(1, round(h * target / w))
        else:
            new_h = target
            new_w = max(1, round(w * target / h))

        # If the target is larger than the source there is nothing useful to
        # downscale; pass the image through and let the upscale stage handle
        # any size change.
        if new_w >= w and new_h >= h:
            return image.copy()

        if not gamma:
            # Cheap path: Pillow does a fine job in sRGB if the user wants it.
            return image.resize((new_w, new_h), Image.Resampling.LANCZOS)

        # Gamma-correct path. We do the actual averaging via Pillow's
        # BILINEAR resize on the linear-light buffer; this is much faster
        # than a hand-rolled block average and produces effectively the
        # same result for the integer downscale factors we care about.
        arr = np.asarray(image.convert("RGBA"), dtype=np.uint8)
        rgb = arr[..., :3].astype(np.float32) / 255.0
        linear = srgb_to_linear(rgb)
        # Pillow doesn't accept float32 directly; round-trip via a 16-bit
        # mode would lose us nothing but adds complexity, so we operate on
        # the linear data in numpy and convert to a small uint8 image.
        linear_u8 = np.clip(linear * 255.0, 0, 255).astype(np.uint8)
        linear_img = Image.fromarray(linear_u8, mode="RGB").resize(
            (new_w, new_h), Image.Resampling.BILINEAR
        )
        small_linear = np.asarray(linear_img, dtype=np.float32) / 255.0
        small_srgb = linear_to_srgb(small_linear)
        small_u8 = np.clip(small_srgb * 255.0, 0, 255).astype(np.uint8)

        # Preserve alpha by independently downsampling it in sRGB space
        # (alpha is not gamma-encoded). If the input had no alpha we just
        # return RGB.
        if image.mode == "RGBA":
            alpha = Image.fromarray(arr[..., 3], mode="L").resize(
                (new_w, new_h), Image.Resampling.BILINEAR
            )
            out = np.dstack([small_u8, np.asarray(alpha, dtype=np.uint8)])
            return Image.fromarray(out, mode="RGBA")
        return Image.fromarray(small_u8, mode="RGB")


class UpscaleStage(Stage):
    """Nearest-neighbor upscale to a display-friendly size.

    This stage exists so the pipeline's *display* output looks like pixel
    art (big crunchy squares) while the *true-resolution* output remains at
    the actual sprite size. The pipeline calls upscale only when producing
    the display-sized image.
    """

    name = "upscale"

    @classmethod
    def default_params(cls) -> dict[str, Any]:
        return {"display_size": 1024}  # longest side after upscale

    def apply(self, image: Image.Image) -> Image.Image:
        target = int(self.params.get("display_size", 1024))
        w, h = image.size
        # Pick an integer scale factor so pixels line up perfectly. Going
        # to a non-integer multiple with NEAREST creates uneven pixel sizes
        # which is exactly the artifact pixel art is meant to avoid.
        scale = max(1, target // max(w, h))
        return image.resize((w * scale, h * scale), Image.Resampling.NEAREST)
