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

from PIL import Image, ImageDraw


def write_true_resolution(image: Image.Image, path: str | Path, **_: object) -> None:
    """Save the image at its current (small) resolution as a PNG.

    The pipeline already produced this image at the pixel-art grid size;
    we just need to encode it. The extra ``**_`` collects any options the
    export dialog throws our way for API uniformity.
    """
    image.save(Path(path), format="PNG", optimize=True)


def write_upscaled(
    image: Image.Image,
    path: str | Path,
    scale: int = 8,
    grid: bool = False,
    grid_color: tuple[int, int, int, int] = (0, 0, 0, 80),
    **_: object,
) -> None:
    """Save a nearest-neighbor upscale at ``scale``× the input.

    This is the file you'd post on social media to show the result: large,
    crisp, every pixel visible.

    When ``grid=True`` (and ``scale >= 2``) the result is composited with
    a 1-px line at every pixel boundary, using ``grid_color`` (RGBA,
    0..255). The grid is opt-in because for plain "make a big PNG" use
    cases (sprite sheets, social posts) lines would just be noise. The
    ``scale < 2`` short-circuit mirrors the live preview overlay: at
    1× upscale the grid would cover every pixel and be useless.
    """
    if scale < 1:
        raise ValueError(f"scale must be >= 1; got {scale}")
    w, h = image.size
    upscaled = image.resize((w * scale, h * scale), Image.Resampling.NEAREST)

    if grid and scale >= 2:
        # Draw onto a transparent overlay then alpha-composite so the
        # caller-supplied alpha actually behaves like transparency on
        # both RGB and RGBA inputs. Drawing directly onto an RGB image
        # would treat the alpha component as ignored and we'd lose the
        # opacity setting entirely.
        upscaled_rgba = upscaled.convert("RGBA") if upscaled.mode != "RGBA" else upscaled
        overlay = Image.new("RGBA", upscaled_rgba.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        big_w, big_h = upscaled_rgba.size
        # ``range(0, n + 1, scale)`` includes the trailing boundary at x=n
        # and y=n so the rightmost / bottom edges get their own line —
        # matching the live preview which draws lines on both sides of
        # every cell, including the outermost.
        for x in range(0, big_w + 1, scale):
            # ImageDraw clamps to image bounds, so an x == big_w call
            # paints a one-pixel-wide column at the image's right edge.
            draw.line([(x, 0), (x, big_h)], fill=grid_color, width=1)
        for y in range(0, big_h + 1, scale):
            draw.line([(0, y), (big_w, y)], fill=grid_color, width=1)
        upscaled = Image.alpha_composite(upscaled_rgba, overlay)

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
