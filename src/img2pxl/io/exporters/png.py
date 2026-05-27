"""PNG exporters — both true-resolution and upscaled-with-hard-edges.

Pillow handles the actual PNG encoding; this module just makes sure the
right size and resampling are used and provides a stable function signature
the export dialog can call generically.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image


def write_true_resolution(image: Image.Image, path: str | Path, **_: object) -> None:
    """Save the image at its current (small) resolution as a PNG.

    The pipeline already produced this image at the pixel-art grid size;
    we just need to encode it. The extra ``**_`` collects any options the
    export dialog throws our way for API uniformity.
    """
    image.save(Path(path), format="PNG", optimize=True)


def write_upscaled(image: Image.Image, path: str | Path, scale: int = 8, **_: object) -> None:
    """Save a nearest-neighbor upscale at ``scale``× the input.

    This is the file you'd post on social media to show the result: large,
    crisp, every pixel visible.
    """
    if scale < 1:
        raise ValueError(f"scale must be >= 1; got {scale}")
    w, h = image.size
    upscaled = image.resize((w * scale, h * scale), Image.Resampling.NEAREST)
    upscaled.save(Path(path), format="PNG", optimize=True)
