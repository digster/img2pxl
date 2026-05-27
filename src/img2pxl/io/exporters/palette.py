"""Palette-file exporters.

Three formats, each driven by the same input — the unique colors of the
image — and each exposing the same ``write_<fmt>(image, path)`` signature
so the export dialog can call them generically.

* ``.gpl`` (GIMP) — plain text, widely supported (also reads in Krita,
  Inkscape, Aseprite).
* ``.ase`` (Adobe Swatch Exchange) — binary, opens in Photoshop, Illustrator,
  Affinity, Aseprite, and most modern raster editors.
* ``.hex`` — one ``rrggbb`` color per line. Trivially scriptable, opens
  cleanly in Lospec and most pixel-art tools' "import palette" dialogs.
"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
from PIL import Image


# ---------------------------------------------------------------------------
# Common helper: extract the unique color list from an image.
# ---------------------------------------------------------------------------


def _extract_palette(image: Image.Image) -> np.ndarray:
    """Return the image's distinct RGB colors as an (N, 3) uint8 array.

    Fully transparent pixels are excluded (their RGB is usually meaningless).
    The order matches each color's first appearance when reading top-to-
    bottom, left-to-right — so the most common "background" colors typically
    sort to the front of the palette.
    """
    rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    rgb = rgba[..., :3].reshape(-1, 3)
    alpha = rgba[..., 3].reshape(-1)
    visible = rgb[alpha > 0]
    if len(visible) == 0:
        return np.zeros((0, 3), dtype=np.uint8)
    # np.unique with return_index lets us recover first-appearance order,
    # which is what makes the palette feel "sensible" to humans.
    _, idx = np.unique(visible, axis=0, return_index=True)
    order = np.sort(idx)
    return visible[order]


# ---------------------------------------------------------------------------
# .gpl (GIMP)
# ---------------------------------------------------------------------------


def write_gpl(image: Image.Image, path: str | Path, name: str = "img2pxl", **_: object) -> None:
    """Write a GIMP-style palette file."""
    colors = _extract_palette(image)
    lines = [
        "GIMP Palette",
        f"Name: {name}",
        f"Columns: {min(len(colors), 16)}",
        "#",
    ]
    for r, g, b in colors:
        lines.append(f"{int(r):3d} {int(g):3d} {int(b):3d}\t#{int(r):02x}{int(g):02x}{int(b):02x}")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# .hex (Lospec-compatible)
# ---------------------------------------------------------------------------


def write_hex(image: Image.Image, path: str | Path, **_: object) -> None:
    """Write a plain ``rrggbb``-per-line palette file."""
    colors = _extract_palette(image)
    lines = [f"{int(r):02x}{int(g):02x}{int(b):02x}" for r, g, b in colors]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# .ase (Adobe Swatch Exchange)
#
# File layout (big-endian throughout):
#   "ASEF"                                signature (4 bytes)
#   uint16 version_major (1) uint16 version_minor (0)
#   uint32 block_count
#   per block:
#     uint16 block_type   (0x0001 = color entry)
#     uint32 block_length
#     uint16 name_len_chars  (includes trailing NUL)
#     UTF-16BE name (name_len * 2 bytes)
#     "RGB "             4-byte color model tag
#     float32 r, g, b   (each in [0, 1])
#     uint16 color_type (0 = global, 1 = spot, 2 = normal)
# ---------------------------------------------------------------------------


def write_ase(image: Image.Image, path: str | Path, **_: object) -> None:
    """Write an Adobe Swatch Exchange (.ase) file."""
    colors = _extract_palette(image)

    # ASE strings are null-terminated UTF-16BE. We build the terminator via
    # chr(0) rather than a backslash escape because the file-writer toolchain
    # used to author this module turned literal \0 escapes into real null
    # bytes in the source file itself.
    NUL = chr(0)

    blocks = bytearray()
    for i, (r, g, b) in enumerate(colors):
        # Name like "C001 #ffaa00" — short and informative.
        name = f"C{i + 1:03d} #{int(r):02x}{int(g):02x}{int(b):02x}" + NUL
        name_utf16 = name.encode("utf-16-be")
        name_len_chars = len(name)  # includes the trailing null

        body = bytearray()
        body += struct.pack(">H", name_len_chars)
        body += name_utf16
        body += b"RGB "
        body += struct.pack(">f", int(r) / 255.0)
        body += struct.pack(">f", int(g) / 255.0)
        body += struct.pack(">f", int(b) / 255.0)
        body += struct.pack(">H", 2)  # color_type = normal

        blocks += struct.pack(">H", 0x0001)        # block_type = color entry
        blocks += struct.pack(">I", len(body))     # block_length
        blocks += body

    header = b"ASEF" + struct.pack(">HH", 1, 0) + struct.pack(">I", len(colors))
    Path(path).write_bytes(header + bytes(blocks))
