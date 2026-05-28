"""SVG exporter — one ``<rect>`` per run of identical-color pixels.

The naive "one rect per pixel" approach produces enormous files (4k+ nodes
for a tiny 64×64 sprite) and slows browsers down. Horizontal run-length
grouping reduces a typical quantized image by 5×–15× with zero visual
difference: we walk each row and emit one rect for every consecutive run
of the same color.

Vertical / rectangular grouping would compress further but adds quite a
bit of code; horizontal-only is a good 80/20 trade.
"""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
from PIL import Image


def write(
    image: Image.Image,
    path: str | Path,
    scale: int = 16,
    grid: bool = False,
    grid_color: tuple[int, int, int, int] = (0, 0, 0, 80),
    **_: object,
) -> None:
    """Serialize ``image`` to an SVG file at ``path``.

    Each source pixel becomes a ``scale × scale`` unit square in the SVG
    coordinate system. The SVG's ``viewBox`` matches ``image.size * scale``
    so it scales cleanly when embedded at any display size.

    When ``grid=True`` (and ``scale >= 2``) a second ``<g>`` of ``<line>``
    elements is emitted after the rects, painting a 1-unit-wide grid at
    every pixel boundary in ``grid_color`` (RGBA, 0..255). Vector lines
    stay crisp at any zoom in a browser — the same property that makes
    the live preview overlay use a cosmetic pen.
    """
    if scale < 1:
        raise ValueError(f"scale must be >= 1; got {scale}")

    arr = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    h, w, _ = arr.shape

    rects: list[str] = []

    for y in range(h):
        x = 0
        while x < w:
            r, g, b, a = (int(v) for v in arr[y, x])
            # Skip fully transparent pixels — they contribute nothing and
            # leaving them out keeps the file smaller.
            if a == 0:
                x += 1
                continue
            # Find the run end: longest x' such that all pixels in [x, x')
            # share this color and alpha.
            run_end = x + 1
            while run_end < w and tuple(arr[y, run_end]) == (r, g, b, a):
                run_end += 1
            run_len = run_end - x
            fill = f"#{r:02x}{g:02x}{b:02x}"
            if a < 255:
                rects.append(
                    f'<rect x="{x * scale}" y="{y * scale}" '
                    f'width="{run_len * scale}" height="{scale}" '
                    f'fill="{fill}" fill-opacity="{a / 255.0:.3f}"/>'
                )
            else:
                rects.append(
                    f'<rect x="{x * scale}" y="{y * scale}" '
                    f'width="{run_len * scale}" height="{scale}" '
                    f'fill="{fill}"/>'
                )
            x = run_end

    # Optional grid overlay. We render this as its own <g> *after* the
    # rects group so it paints on top — SVG honours document order for
    # z-stacking. ``stroke-opacity`` (0..1) is the vector-format analog
    # of the live preview's QColor alpha; converting from 0..255 here
    # keeps the data flow Qt-free in this module.
    grid_group = ""
    if grid and scale >= 2:
        r, g, b, a = grid_color
        opacity = a / 255.0
        stroke = f"rgb({r},{g},{b})"
        grid_lines: list[str] = []
        # Inclusive endpoints (range stop = w*scale + 1) so the rightmost
        # and bottom edges get their own line — same as the PNG bake and
        # the live preview overlay.
        for x in range(0, w * scale + 1, scale):
            grid_lines.append(
                f'<line x1="{x}" y1="0" x2="{x}" y2="{h * scale}" '
                f'stroke="{stroke}" stroke-opacity="{opacity:.3f}" stroke-width="1"/>'
            )
        for y in range(0, h * scale + 1, scale):
            grid_lines.append(
                f'<line x1="0" y1="{y}" x2="{w * scale}" y2="{y}" '
                f'stroke="{stroke}" stroke-opacity="{opacity:.3f}" stroke-width="1"/>'
            )
        # ``shape-rendering="crispEdges"`` on the group keeps the 1-unit
        # lines from getting anti-aliased away in some renderers; the
        # outer <svg> already sets the same hint, but per-group is a
        # cheap safety net.
        grid_group = (
            f'<g shape-rendering="crispEdges">{"".join(grid_lines)}</g>'
        )

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {w * scale} {h * scale}" '
        f'shape-rendering="crispEdges" '
        f'width="{w * scale}" height="{h * scale}">'
        # Group everything so users can transform the whole thing in their
        # editor of choice. The title makes the file discoverable in tools.
        f'<title>{escape("img2pxl export")}</title>'
        f'<g>{"".join(rects)}</g>'
        f'{grid_group}'
        f'</svg>'
    )
    Path(path).write_text(svg, encoding="utf-8")
