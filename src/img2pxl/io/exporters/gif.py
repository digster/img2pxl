"""GIF exporters — static and animated-progressive.

Static is straightforward: convert to ``P`` mode (palette) and save as GIF;
Pillow handles the LZW encoding.

The animated-progressive flavor is more interesting: we re-run the
quantize stage at *increasing* color counts (2, 4, 8, …, target) and emit
one GIF frame per step. The result is a short looping animation showing
the conversion from "barely anything" to "final palette" — fun to share.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

# We deliberately import the stage rather than the high-level Pipeline so
# this exporter can be driven directly from a script that already has a
# small quantized image and just wants the animation.
from img2pxl.core.stages.quantize import QuantizeStage


def write_static(image: Image.Image, path: str | Path, **_: object) -> None:
    """Save a single-frame GIF using an adaptive palette."""
    # GIF only supports 256 colors so we use ADAPTIVE to pick the best fit
    # for the colors currently in the image.
    palette_img = image.convert("RGB").convert(
        "P", palette=Image.Palette.ADAPTIVE, colors=256
    )
    palette_img.save(Path(path), format="GIF", optimize=True)


def write_animated_progressive(
    image: Image.Image,
    path: str | Path,
    frame_ms: int = 250,
    **_: object,
) -> None:
    """Save an animated GIF showing progressive quantization.

    Frames step through ``2, 4, 8, 16, …`` colors up to whatever the image
    already contains, ending on the final palette. Useful as an export-time
    "look how this was built" animation. The final frame holds twice as
    long so the eye can rest on the finished result.
    """
    rgb = image.convert("RGB")

    # Cap at 64 distinct colors; beyond that the visual progression isn't
    # interesting and the GIF gets needlessly large.
    color_steps = []
    n = 2
    while n <= 64:
        color_steps.append(n)
        n *= 2

    frames: list[Image.Image] = []
    quantize = QuantizeStage(enabled=True, method="median_cut")
    for k in color_steps:
        quantize.params["num_colors"] = k
        frame = quantize.apply(rgb).convert("P", palette=Image.Palette.ADAPTIVE, colors=256)
        frames.append(frame)
    # Final frame: the image as-is.
    frames.append(rgb.convert("P", palette=Image.Palette.ADAPTIVE, colors=256))

    durations = [frame_ms] * (len(frames) - 1) + [frame_ms * 2]
    frames[0].save(
        Path(path),
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,          # 0 = loop forever
        disposal=2,      # clear previous frame so frames don't composite
        optimize=True,
    )
