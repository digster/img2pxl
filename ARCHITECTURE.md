# Architecture

This document captures the *why* behind the structure of img2pxl. File-level
docstrings cover the *what*; this file covers the decisions that span
multiple files and would otherwise have to be reconstructed from scratch.

## Big picture

```
                ┌─────────────────────────────────┐
                │            GUI layer            │
                │  (PySide6 widgets, controller,  │
                │   worker thread, export dialog) │
                └────────────────┬────────────────┘
                                 │ params dict, PIL.Image
                                 ▼
                ┌─────────────────────────────────┐
                │           Core pipeline         │
                │   Pipeline → [Stage] → output   │
                │  preprocess → downscale →       │
                │  quantize → dither → edges →    │
                │  outline → upscale              │
                └────────────────┬────────────────┘
                                 │
                ┌────────────────┴────────────────┐
                │              IO layer           │
                │   loader  +  PNG/GIF/SVG/       │
                │   palette (.gpl/.ase/.hex)      │
                └─────────────────────────────────┘
```

Two hard rules keep this clean:

1. **`core/` and `io/` never import from `gui/`.** They use only Pillow,
   numpy, and scipy. This means the pipeline runs headlessly in tests, in
   scripts, and (eventually) in a CLI without dragging a Qt event loop into
   the picture.
2. **`gui/` never reaches into Pillow tensor math or palette parsing
   directly.** It calls `core.pipeline.Pipeline.run(image, params)` and
   `io.exporters.<fmt>.write(image, path, options)`. Widgets describe
   *what the user wants*; they do not implement *how to produce it*.

## Pipeline as ordered Stages

`core/pipeline.py` holds a `Pipeline` of `Stage` instances in a fixed
canonical order. Each `Stage`:

- exposes `enabled: bool` (driven by the GUI's per-stage checkbox)
- carries a `params` dict (driven by the stage's sliders / dropdowns)
- implements `apply(image: PIL.Image) -> PIL.Image` as a pure function

The order is **fixed**, not user-reorderable, because the stages are not
commutative: dithering before quantizing produces nothing useful, edge
detection on a quantized image is much weaker than on the smooth downscale,
and upscaling before quantizing wastes work. A toggle is enough.

The pipeline returns **both** a true-resolution image (e.g. 64×64, what you
want when exporting a sprite for a game) **and** a display-scaled image
(e.g. 1024×1024 with nearest-neighbor upscale, what you want in the preview
pane and as a shareable "pixel art looking" PNG). Exporters can request
either.

## GUI threading model

Running the pipeline synchronously on every slider tick freezes the UI. The
solution is a debounced worker thread:

1. Every widget connects its `valueChanged` / `toggled` / `currentIndexChanged`
   signal to `Controller.on_params_changed()`.
2. `on_params_changed` sets a "dirty" flag and (re)starts a 100 ms `QTimer`.
   Multiple rapid changes coalesce into one job.
3. When the timer fires, the current parameter snapshot is dispatched to
   `Worker` (running in its own `QThread`).
4. While `Worker` is busy, additional changes update a "next params" slot
   instead of queuing. When the worker finishes, it picks up the latest
   snapshot if one exists. Intermediate snapshots are discarded — the user
   only cares about the result of *their most recent* gesture.
5. `Worker` emits `resultReady(QImage)` back to the main thread, which
   updates the preview pixmap.

This pattern is implemented in `gui/worker.py`. The "drop intermediate jobs"
behavior is the key reason dragging a slider stays smooth even when the
pipeline takes 200 ms per run.

## Color math choices

`core/color.py` is small but load-bearing:

- **sRGB ↔ linear** for gamma-correct downscale. Naive averaging in sRGB
  darkens mid-tones because sRGB encoding is non-linear; we decode to linear
  light, average, then re-encode.
- **sRGB → LAB** for perceptual color distance during palette snapping. RGB
  Euclidean distance does not match human perception; LAB does, well enough
  for our purposes. We avoid pulling in a full color-management library by
  hand-coding the D65 transform.
- **scipy `cKDTree`** wraps the LAB-space palette so nearest-color lookups
  are O(log N) per pixel instead of O(N), which matters once the palette has
  more than a handful of colors.

## File / format discovery

`io/loader.py` is intentionally permissive: anything Pillow can open is
accepted, including animated GIFs (we take the first frame and log a
warning) and palette-mode (`P`) or grayscale (`L`) images (we convert to
`RGB` or `RGBA` on entry). After the loader, the rest of the codebase only
ever sees `RGB` or `RGBA` images.

Each exporter in `io/exporters/` exposes a single `write(image, path,
options)` function and is independently importable. Adding a new format is
"create one file, register it in the export dialog's options list" — no
other file changes are required. The native Aseprite writer
(`io/exporters/aseprite.py`) is the most format-heavy example: it builds a
1.3+ `.aseprite` document with a 128-byte header, single frame, layer
chunk, embedded new-palette chunk, and zlib-compressed RGBA cel, all in
little-endian byte order (in contrast to the big-endian `.ase` palette
file from the sibling `palette.py`).

## Project / tooling conventions

- **uv** is the only supported dependency manager. `uv sync` from a fresh
  clone is expected to be sufficient.
- **`src/` layout** so tests run against the installed package, not the
  in-tree source. `pyproject.toml`'s `[tool.pytest.ini_options]` adds `src`
  to `pythonpath` so `uv run pytest` works without a manual editable install.
- **Tests live in `tests/`** and use only the public API of each module
  (`from img2pxl.core.stages.downscale import DownscaleStage`, etc.).
  Fixtures are tiny PNGs in `tests/fixtures/`; we deliberately do *not*
  commit large reference images.
- **No CLAUDE.md content is checked in.** Per the user's global convention
  the file exists but is empty; project-specific guidance lives in this
  file and the README.
