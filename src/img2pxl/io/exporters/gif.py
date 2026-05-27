"""GIF exporters — static, animated-progressive, and animated-real.

Three flavors:

* :func:`write_static` — single-frame GIF with adaptive palette.
* :func:`write_animated_progressive` — the playful "watch the
  pixelation happen" flavor: re-run quantize at increasing color counts
  and emit one frame per step. Same input image throughout — the *only*
  thing changing is the color budget.
* :func:`write_animated_real` — true frame-by-frame animation. Takes
  a list of frames already processed by the pipeline (so the global
  palette is already locked in) and packs them into one looping GIF.

All three use Pillow's LZW encoder under ``format="GIF"``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import numpy as np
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


def write_animated_real(
    frames: Sequence[Image.Image],
    path: str | Path,
    frame_ms: int = 100,
    loop_forever: bool = True,
    palette: np.ndarray | None = None,
    **_: object,
) -> None:
    """Save a real frame-by-frame animated GIF.

    GIF can only hold 256 colors total. The caller is expected to have
    already constrained the input frames to a shared palette (typically
    via :func:`img2pxl.core.animation.derive_global_palette` and
    :meth:`img2pxl.core.pipeline.Pipeline.run_sequence`). If ``palette``
    is supplied here, we additionally lock every frame to that palette
    at encode-time using ``Image.Palette.ADAPTIVE`` with the same color
    set — which prevents Pillow from re-quantizing per-frame and
    introducing palette drift between frames.

    GIF's transparency model is single-color (one fully-transparent
    palette index, the rest fully opaque). The pipeline produces RGB or
    RGBA frames; we convert to RGB before encoding so a leftover alpha
    channel doesn't accidentally pick up Pillow's auto-transparency
    heuristics and cause flicker.
    """
    if not frames:
        raise ValueError("write_animated_real: frames must be non-empty")

    rgb_frames = [f.convert("RGB") for f in frames]
    palette_frames = [_to_p_mode(f, palette) for f in rgb_frames]

    palette_frames[0].save(
        Path(path),
        format="GIF",
        save_all=True,
        append_images=palette_frames[1:],
        duration=int(frame_ms),
        loop=0 if loop_forever else 1,
        # disposal=2 ("restore to background") prevents successive frames
        # from compositing onto each other, which would look like ghosting
        # on inputs with transparency.
        disposal=2,
        optimize=True,
    )


def _to_p_mode(frame: Image.Image, palette: np.ndarray | None) -> Image.Image:
    """Convert an RGB frame to GIF-friendly P mode.

    When a shared ``palette`` is given we hand it to Pillow's ``remap_palette``
    path so every frame snaps to the *same* color indices — Pillow won't
    re-derive an adaptive palette per frame.
    """
    if palette is None:
        return frame.convert("P", palette=Image.Palette.ADAPTIVE, colors=256)

    arr = np.asarray(palette, dtype=np.uint8)
    if arr.ndim != 2 or arr.shape[1] != 3:
        raise ValueError(f"palette must have shape (N, 3); got {arr.shape}")
    if arr.shape[0] > 256:
        arr = arr[:256]

    # Build a Pillow palette image, then quantize the frame against it.
    # Pillow's ``quantize(palette=...)`` rewrites the frame's pixels to the
    # nearest entry in the supplied palette — that's exactly the "freeze
    # the palette across frames" guarantee we want for animation.
    palette_image = Image.new("P", (1, 1))
    flat = list(arr.reshape(-1)) + [0] * (768 - arr.size)  # pad to 256*3
    palette_image.putpalette(flat[:768])
    return frame.quantize(palette=palette_image, dither=Image.Dither.NONE)
