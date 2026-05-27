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


def write(image: Image.Image, path: str | Path, scale: int = 16, **_: object) -> None:
    """Serialize ``image`` to an SVG file at ``path``.

    Each source pixel becomes a ``scale × scale`` unit square in the SVG
    coordinate system. The SVG's ``viewBox`` matches ``image.size * scale``
    so it scales cleanly when embedded at any display size.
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

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {w * scale} {h * scale}" '
        f'shape-rendering="crispEdges" '
        f'width="{w * scale}" height="{h * scale}">'
        # Group everything so users can transform the whole thing in their
        # editor of choice. The title makes the file discoverable in tools.
        f'<title>{escape("img2pxl export")}</title>'
        f'<g>{"".join(rects)}</g>'
        f'</svg>'
    )
    Path(path).write_text(svg, encoding="utf-8")
