"""PNG exporters — true-resolution, upscaled, and animated (APNG).

Pillow handles the actual encoding; this module just makes sure the
right size and resampling are used and provides a stable function signature
the export dialog can call generically.

Animated PNG (APNG) support relies on Pillow ≥ 9.4's ``save_all=True``
path for ``format="PNG"``. The interface mirrors the animated-GIF writer
so the export dialog can treat the two interchangeably.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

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


def write_animated(
    frames: Sequence[Image.Image],
    path: str | Path,
    frame_ms: int = 100,
    loop_forever: bool = True,
    **_: object,
) -> None:
    """Save a sequence of frames as an Animated PNG (APNG).

    Why APNG and not just animated GIF? APNG preserves full 8-bit alpha
    and the original RGB color (no 256-color palette ceiling), so it's
    the right output when the source pipeline keeps anti-aliased edges
    or partial transparency. The compressed file is larger than GIF for
    the same content, but the visual fidelity is meaningfully better.

    ``loop_forever=True`` writes ``loop=0`` (the APNG convention for
    infinite playback); ``False`` writes ``loop=1`` for a one-shot.
    """
    if not frames:
        raise ValueError("write_animated: frames must be non-empty")

    # APNG works equally well with RGB or RGBA. Promote to RGBA only when
    # at least one input frame carries alpha — otherwise we'd bloat the
    # file unnecessarily.
    target_mode = "RGBA" if any(f.mode == "RGBA" for f in frames) else "RGB"
    converted = [f.convert(target_mode) if f.mode != target_mode else f for f in frames]

    converted[0].save(
        Path(path),
        format="PNG",
        save_all=True,
        append_images=list(converted[1:]),
        duration=int(frame_ms),
        loop=0 if loop_forever else 1,
        optimize=True,
    )
