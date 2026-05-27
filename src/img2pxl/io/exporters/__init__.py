"""Per-format exporters.

Each module exposes a single ``write(image, path, **options)`` function. The
GUI's export dialog iterates over a registry assembled here so that adding a
new format is a one-file change.
"""

from img2pxl.io.exporters import aseprite, gif, palette, png, svg

# Registry consumed by the export dialog. Each entry is:
#   (format_id, human_label, default_extension, writer_callable, options_schema)
# The options_schema is a list of (key, type, default, label) tuples so the
# dialog can build matching widgets without each format having to know about
# Qt.
EXPORTERS = [
    ("png_true",    "PNG (true resolution)", ".png",  png.write_true_resolution, []),
    ("png_upscale", "PNG (upscaled, hard edges)", ".png", png.write_upscaled, [("scale", int, 8, "Scale factor")]),
    # Native Aseprite document — not to be confused with the palette-only
    # Adobe Swatch Exchange (.ase) below; "aseprite" is the editor's own
    # multi-layer file format.
    ("aseprite",    "Aseprite (.aseprite, native)", ".aseprite", aseprite.write, []),
    ("gif_static",  "GIF (static)",           ".gif",  gif.write_static, []),
    ("gif_anim",    "GIF (animated, progressive pixelation)", ".gif", gif.write_animated_progressive, [("frame_ms", int, 250, "Frame duration (ms)")]),
    ("svg",         "SVG (one <rect> per pixel)", ".svg", svg.write, [("scale", int, 16, "SVG pixel size")]),
    ("palette_gpl", "Palette: GIMP (.gpl)",   ".gpl",  palette.write_gpl, []),
    ("palette_ase", "Palette: Adobe (.ase)",  ".ase",  palette.write_ase, []),
    ("palette_hex", "Palette: plain (.hex)",  ".hex",  palette.write_hex, []),
]
