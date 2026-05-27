"""Preset palettes and palette-file parsers.

A palette here is just an ``np.ndarray`` of shape ``(N, 3)`` and dtype
``uint8`` — N RGB triplets. We keep representation as simple as possible so
the quantize stage can build a KD-tree once and reuse it across runs.

Two ways to obtain a palette:

* :func:`get_preset` — looks up one of the hard-coded retro palettes by name.
* :func:`load_palette_file` — parses an external ``.gpl`` (GIMP) or ``.hex``
  file. Adobe ``.ase`` *export* lives in :mod:`img2pxl.io.exporters.palette`
  because we only need to *write* it; loading is not (yet) supported.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np


# ---------------------------------------------------------------------------
# Preset palettes
#
# These are the small palettes most users immediately recognize. Picking
# accurate values matters — "the NES palette" is in fact ambiguous (there
# are several reconstructions); we use Nesdev's most-cited approximation.
# ---------------------------------------------------------------------------

# Game Boy DMG — the original 4 shades of pea-soup green.
GAMEBOY_DMG: list[str] = [
    "#0f380f", "#306230", "#8bac0f", "#9bbc0f",
]

# PICO-8 — Lexaloffle's 16-color fantasy console palette.
PICO8: list[str] = [
    "#000000", "#1d2b53", "#7e2553", "#008751",
    "#ab5236", "#5f574f", "#c2c3c7", "#fff1e8",
    "#ff004d", "#ffa300", "#ffec27", "#00e436",
    "#29adff", "#83769c", "#ff77a8", "#ffccaa",
]

# CGA — IBM Color Graphics Adapter, mode 4 palette 1 high-intensity (the
# infamous cyan/magenta/white/black combo) plus the rest of the 16-color set.
CGA_16: list[str] = [
    "#000000", "#0000aa", "#00aa00", "#00aaaa",
    "#aa0000", "#aa00aa", "#aa5500", "#aaaaaa",
    "#555555", "#5555ff", "#55ff55", "#55ffff",
    "#ff5555", "#ff55ff", "#ffff55", "#ffffff",
]

# Commodore 64 — the classic 16-color palette (Pepto's well-known recreation).
C64: list[str] = [
    "#000000", "#ffffff", "#880000", "#aaffee",
    "#cc44cc", "#00cc55", "#0000aa", "#eeee77",
    "#dd8855", "#664400", "#ff7777", "#333333",
    "#777777", "#aaff66", "#0088ff", "#bbbbbb",
]

# MSX1 — the 15 unique colors of the TMS9918 video chip (plus transparent,
# which we drop because pixel art is always opaque here).
MSX1: list[str] = [
    "#000000", "#cacaca", "#ffffff", "#b75e51",
    "#d96459", "#fe877c", "#cac15e", "#dda65b",
    "#3ca042", "#74d07d", "#5955df", "#7e75f0",
    "#b565b3", "#b95e51", "#3e9c8c",
]

# ZX Spectrum — 15 unique colors (8 normal + 8 bright, minus duplicate black).
ZX_SPECTRUM: list[str] = [
    "#000000", "#0000d8", "#d80000", "#d800d8",
    "#00d800", "#00d8d8", "#d8d800", "#d8d8d8",
    "#0000ff", "#ff0000", "#ff00ff", "#00ff00",
    "#00ffff", "#ffff00", "#ffffff",
]

# NES — 2C02 PPU. Hundreds of approximations exist; this is FirebrandX's
# "NES Classic Mini" palette which is widely used as a sensible default.
NES: list[str] = [
    "#666666", "#002a88", "#1412a7", "#3b00a4", "#5c007e", "#6e0040", "#6c0600", "#561d00",
    "#333500", "#0b4800", "#005200", "#004f08", "#00404d", "#000000", "#000000", "#000000",
    "#adadad", "#155fd9", "#4240ff", "#7527fe", "#a01acc", "#b71e7b", "#b53120", "#994e00",
    "#6b6d00", "#388700", "#0c9300", "#008f32", "#007c8d", "#000000", "#000000", "#000000",
    "#fffeff", "#64b0ff", "#9290ff", "#c676ff", "#f36aff", "#fe6ecc", "#fe8170", "#ea9e22",
    "#bcbe00", "#88d800", "#5ce430", "#45e082", "#48cdde", "#4f4f4f", "#000000", "#000000",
    "#fffeff", "#c0dfff", "#d3d2ff", "#e8c8ff", "#fbc2ff", "#fec4ea", "#feccc5", "#f7d8a5",
    "#e4e594", "#cfef96", "#bdf4ab", "#b3f3cc", "#b5ebf2", "#b8b8b8", "#000000", "#000000",
]


# Map user-facing display name -> raw hex list. The GUI's combo box reads
# this dict's keys; the order matters for presentation.
PRESETS: dict[str, list[str]] = {
    "Game Boy DMG (4)":  GAMEBOY_DMG,
    "PICO-8 (16)":       PICO8,
    "CGA 16":            CGA_16,
    "Commodore 64 (16)": C64,
    "MSX1 (15)":         MSX1,
    "ZX Spectrum (15)":  ZX_SPECTRUM,
    "NES (56)":          NES,
}


# ---------------------------------------------------------------------------
# Conversion + parsing helpers
# ---------------------------------------------------------------------------


def hex_list_to_array(hexes: list[str]) -> np.ndarray:
    """Convert a list of ``#rrggbb`` strings to an ``(N, 3) uint8`` array."""
    out = np.zeros((len(hexes), 3), dtype=np.uint8)
    for i, h in enumerate(hexes):
        h = h.strip().lstrip("#")
        if len(h) != 6:
            raise ValueError(f"Expected #RRGGBB hex color, got {hexes[i]!r}")
        out[i] = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    return out


def get_preset(name: str) -> np.ndarray:
    """Return the named preset palette as an ``(N, 3) uint8`` array."""
    if name not in PRESETS:
        raise KeyError(f"Unknown preset palette {name!r}. Known: {sorted(PRESETS)}")
    return hex_list_to_array(PRESETS[name])


def load_palette_file(path: str | Path) -> np.ndarray:
    """Parse a ``.gpl`` (GIMP) or ``.hex`` palette file from disk.

    .gpl format
        Header line ``GIMP Palette`` followed by optional ``Name:``,
        ``Columns:``, and ``#``-prefixed comment lines, then one color per
        line: ``R G B  optional name``.
    .hex format
        One ``#rrggbb`` (or ``rrggbb``) color per line. Comments after
        ``#`` *within* a line are not supported because the leading ``#`` is
        ambiguous with the color marker; full-line comments starting with
        ``;`` are skipped.
    """
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()

    if suffix == ".gpl":
        return _parse_gpl(text)
    if suffix == ".hex":
        return _parse_hex(text)
    raise ValueError(f"Unsupported palette file extension: {suffix!r}")


def _parse_gpl(text: str) -> np.ndarray:
    colors: list[tuple[int, int, int]] = []
    for raw in text.splitlines():
        line = raw.strip()
        # Skip empty lines, header, comments, and key-value metadata.
        if not line or line.startswith("#") or line.startswith("GIMP Palette"):
            continue
        if ":" in line and not line[0].isdigit():
            # e.g. "Name: My Palette" or "Columns: 16"
            continue
        # Color line: "R G B" with optional name after.
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            r, g, b = (int(parts[0]), int(parts[1]), int(parts[2]))
        except ValueError:
            continue
        colors.append((r, g, b))
    if not colors:
        raise ValueError("No colors found in .gpl file")
    return np.array(colors, dtype=np.uint8)


def _parse_hex(text: str) -> np.ndarray:
    raw_lines = [ln.strip() for ln in text.splitlines()]
    hexes = [ln for ln in raw_lines if ln and not ln.startswith(";")]
    return hex_list_to_array(hexes)
