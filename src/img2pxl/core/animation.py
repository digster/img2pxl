"""Animation helpers — palette derivation across a frame sequence.

This module exists so :class:`~img2pxl.core.pipeline.Pipeline` can stay
focused on per-image orchestration while the animation export path
shares one piece of cross-cutting logic: building **one** palette that
all frames will be quantized into. Without this step, each frame would
get its own adaptive palette and the output would flicker noticeably.

The chosen algorithm is unfussy and very fast:

1. Sample ``min(sample_count, N)`` evenly-spaced frame indices.
2. LANCZOS-downscale each sample so the union fits inside
   ``sample_max_pixels`` (default 500k). A 4K, 200-frame animation
   sampled at 8 frames would otherwise concatenate ~500 MP raw pixels
   into the quantizer, which is wasteful and slow without improving
   palette quality.
3. Stack the sampled pixels into one synthetic RGB image.
4. Run Pillow's ``MEDIANCUT`` on it.
5. Return the resulting ``(num_colors, 3) uint8`` palette.

Pillow's quantizer is used (not k-means) for two reasons: it matches
the single-frame default users see in the GUI's quantize stage, and it
runs ~30× faster on the modest input sizes we hand it — important when
this runs on a UI-blocking path right before export.
"""

from __future__ import annotations

import numpy as np
from PIL import Image


def derive_global_palette(
    frames: list[Image.Image],
    *,
    num_colors: int,
    sample_count: int = 8,
    sample_max_pixels: int = 500_000,
) -> np.ndarray:
    """Return one ``(num_colors, 3) uint8`` palette covering a sequence.

    ``num_colors`` is clamped to ``[1, 256]`` — Pillow's quantizer accepts
    at most 256, and a zero-color palette is meaningless. The returned
    palette may legitimately contain fewer than ``num_colors`` rows if
    the union of sampled pixels has only that many distinct colors;
    callers should use ``palette.shape[0]`` rather than assuming.
    """
    if not frames:
        raise ValueError("derive_global_palette: frames must be non-empty")

    n = max(1, min(int(num_colors), 256))
    samples = min(max(1, int(sample_count)), len(frames))

    # Evenly-spaced indices, inclusive of both ends. For samples == 1 we
    # take the first frame (linspace would give the middle, which is
    # arguably worse for the common "still GIF" case).
    if samples == 1:
        indices = [0]
    else:
        indices = [int(round(i)) for i in np.linspace(0, len(frames) - 1, samples)]
        # De-duplicate to defend against frame counts close to ``samples``.
        seen: list[int] = []
        for idx in indices:
            if idx not in seen:
                seen.append(idx)
        indices = seen

    # Per-sample pixel budget. We size *downward* only; if a frame is
    # already smaller than the budget we keep it at native size.
    per_sample_budget = max(1, sample_max_pixels // len(indices))

    sampled_arrays: list[np.ndarray] = []
    for idx in indices:
        frame = frames[idx]
        if frame.mode != "RGB":
            frame = frame.convert("RGB")

        w, h = frame.size
        pixel_count = w * h
        if pixel_count > per_sample_budget:
            # Scale-by-factor so we preserve aspect ratio. sqrt of the
            # ratio gives the linear scale factor that hits the budget.
            scale = (per_sample_budget / pixel_count) ** 0.5
            new_w = max(1, int(w * scale))
            new_h = max(1, int(h * scale))
            frame = frame.resize((new_w, new_h), Image.Resampling.LANCZOS)

        sampled_arrays.append(np.asarray(frame, dtype=np.uint8).reshape(-1, 3))

    # Concatenate all sample pixels into one tall (M, 3) array then re-
    # shape into a synthetic single-row image. The row vs. column choice
    # doesn't matter to median-cut — it's purely a presentation thing
    # for Pillow's quantizer.
    stacked = np.concatenate(sampled_arrays, axis=0)
    synthetic = Image.fromarray(stacked.reshape(-1, 1, 3), mode="RGB")

    quantized = synthetic.quantize(colors=n, method=Image.Quantize.MEDIANCUT)

    # Pillow's palette is a flat 768-byte buffer; only the first 3*N entries
    # are meaningful, but in practice the buffer may report fewer "real"
    # colors than requested (e.g. on inputs with extremely small variety).
    # ``getpalette`` documents that excess bytes after the real palette are
    # implementation-defined, so we trim to whatever the resulting image
    # actually uses.
    raw_palette = quantized.getpalette() or []
    used_colors = quantized.getcolors(maxcolors=256) or []
    used_count = len(used_colors) if used_colors else n
    # Use what Pillow allocated, capped by ``n`` — never expand the
    # palette beyond the requested size.
    out_count = max(1, min(n, used_count if used_count else n))
    flat = np.asarray(raw_palette[: out_count * 3], dtype=np.uint8)
    return flat.reshape(-1, 3)
