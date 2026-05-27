"""Per-format exporters.

Each module exposes one or more ``write*`` functions. The export dialog
iterates over the :data:`EXPORTERS` registry assembled here so that
adding a new format is a one-file change.

Registry tuple shape (6 elements):

    (format_id, human_label, default_extension, writer_callable,
     options_schema, is_animated)

* ``format_id``        — short stable string used in pattern placeholders.
* ``human_label``      — what the user sees as the checkbox text.
* ``default_extension``— used when the user-supplied filename pattern
                         lacks an extension.
* ``writer_callable``  — for static formats: ``writer(image, path, **opts)``.
                         For animated formats (``is_animated=True``):
                         ``writer(frames, path, **opts)`` — the dialog
                         passes a list of pipeline-processed frames.
* ``options_schema``   — list of option specs. Each spec is a 5-tuple
                         ``(key, type, default, label, extra)``:
                             * ``type`` is ``int`` or ``bool``
                             * ``extra`` is ``(min, max)`` for ``int``,
                               ``None`` for ``bool``
                         4-element specs ``(key, type, default, label)``
                         are accepted for backward compatibility and
                         default to ``(1, 64)`` for ints.
* ``is_animated``      — ``True`` if the writer expects a frame list;
                         the export dialog uses this flag to decide
                         whether to route through the threaded animated
                         worker (which can take longer than a UI tick).
"""

from img2pxl.io.exporters import aseprite, gif, palette, png, svg

EXPORTERS = [
    # ----- Static image formats -----
    ("png_true",    "PNG (true resolution)",                ".png",     png.write_true_resolution,         [], False),
    ("png_upscale", "PNG (upscaled, hard edges)",           ".png",     png.write_upscaled,                [("scale", int, 8, "Scale factor", (1, 64))], False),
    # Native Aseprite document — not to be confused with the palette-only
    # Adobe Swatch Exchange (.ase) below; "aseprite" is the editor's own
    # multi-layer file format.
    ("aseprite",    "Aseprite (.aseprite, native)",         ".aseprite", aseprite.write,                   [], False),
    ("gif_static",  "GIF (static)",                          ".gif",     gif.write_static,                  [], False),
    ("gif_anim",    "GIF (animated, progressive pixelation)",".gif",     gif.write_animated_progressive,    [("frame_ms", int, 250, "Frame duration (ms)", (10, 5000))], False),
    ("svg",         "SVG (one <rect> per pixel)",            ".svg",     svg.write,                         [("scale", int, 16, "SVG pixel size", (1, 64))], False),
    ("palette_gpl", "Palette: GIMP (.gpl)",                  ".gpl",     palette.write_gpl,                 [], False),
    ("palette_ase", "Palette: Adobe (.ase)",                 ".ase",     palette.write_ase,                 [], False),
    ("palette_hex", "Palette: plain (.hex)",                 ".hex",     palette.write_hex,                 [], False),

    # ----- Animated formats — writer signature is (frames, path, **opts) -----
    ("gif_anim_real",  "GIF (animated, real frames)",        ".gif",      gif.write_animated_real,
        [("frame_ms",     int,  100, "Frame duration (ms)", (10, 5000)),
         ("sample_count", int,  8,   "Palette samples",      (2, 32)),
         ("loop_forever", bool, True, "Loop forever",        None)], True),
    ("apng_anim",      "APNG (animated, true color)",        ".png",      png.write_animated,
        [("frame_ms",     int,  100, "Frame duration (ms)", (10, 5000)),
         ("loop_forever", bool, True, "Loop forever",        None)], True),
    ("aseprite_anim",  "Aseprite (animated)",                ".aseprite", aseprite.write_animated,
        [("frame_ms",     int,  100, "Frame duration (ms)", (10, 5000))], True),
]
