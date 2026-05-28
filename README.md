# img2pxl

A desktop GUI that converts any raster image into pixel art using a
configurable pipeline, with live preview and multi-format export.

Built on PySide6 (Qt), Pillow, and numpy. The image pipeline is implemented
as a pure-Python module with no Qt dependency, so it is also usable from a
script or notebook.

## Features

### Pipeline (each stage is individually toggleable)

1. **Preprocess** — sharpen, saturation and contrast adjustment before any
   resolution change so detail survives the downscale.
2. **Downscale** — block-average reduction to a target grid (e.g. 64×64).
   Performed in linear-light (gamma-correct) when enabled, which avoids the
   muddy mid-tones you get from naive sRGB averaging. Toggle the gamma
   correction off if you specifically want the classic "muddy" look.
3. **Quantize** — pick one of:
   - Adaptive: median-cut, k-means (LAB-space, perceptual), or octree
   - Posterize: bits-per-channel reduction
   - Preset palette snap: NES, GameBoy, PICO-8, CGA, C64, MSX, ZX Spectrum
   - Custom: load any `.gpl` (GIMP) or `.hex` (plain hex list) palette
   - **Edit in-app**: the palette picker's "Edit…" button opens a modal
     swatch editor — add / delete / reorder / recolor swatches via
     `QColorDialog`, duplicate-from-preset to start from any built-in
     palette, and save your custom palette as `.gpl` / `.hex` / `.ase`
     for reuse.
4. **Dither** — Floyd-Steinberg error diffusion or ordered Bayer (2×2 / 4×4 /
   8×8) matrices, applied against the chosen palette.
5. **Edges** — Sobel edge detection composited as darker pixels for a crisp
   outlined sprite look.
6. **Outline** — thin darker border around contiguous color regions.
7. **Upscale** — nearest-neighbor render at display size with hard pixel
   edges (the "pixel art" appearance most users expect).

### Animation support (animated GIF / APNG inputs)

img2pxl auto-detects animated GIF and APNG inputs. When you open one:

- The preview pane grows a timeline strip — play / pause and a frame
  scrubber — under the side-by-side views. Live pipeline changes
  re-render only the currently-selected frame, so dragging a slider
  stays as responsive as it is on still images.
- At export time, every frame is run through the pipeline with a
  **shared global palette** sampled once from across the sequence. This
  is what prevents the per-frame palette drift that otherwise looks like
  flicker.
- The heavy work runs on a dedicated thread with a progress bar — the
  live-preview worker is untouched, so you can keep scrubbing during the
  export.
- Output formats specifically for animated inputs: animated GIF, APNG
  (preserves anti-aliased edges and partial alpha), and multi-frame
  `.aseprite`.

### Exports (any combination)

- **PNG** — true-resolution (e.g. 64×64) and/or upscaled with hard edges
- **APNG** — animated true-color PNG when the input is animated
- **Aseprite** — native `.aseprite` document (32-bit RGBA + embedded
  palette) that opens directly as an editable sprite in Aseprite 1.3+.
  Multi-frame for animated inputs.
- **GIF** — static with baked-in palette, animated "progressive
  pixelation" showing the conversion in stages, or animated real frames
  (sequence pipeline output, looping)
- **SVG** — one `<rect>` per pixel (with horizontal run-length grouping to
  keep file size sane), resolution-independent
- **Palette files** — `.gpl` (GIMP / Krita), `.ase` (Adobe Swatch /
  Aseprite), `.hex` (plain text)

The main window exposes **Open** and **Export** as one-click toolbar
buttons (in addition to the File menu and the Ctrl+O / Ctrl+E shortcuts).
The Export dialog lets you pick the output folder and tick every format
you want written in a single pass.

The toolbar also has a **Pixel grid** toggle (Ctrl+G, mirrored under the
new View menu) that overlays a 1-pixel-wide grid on the preview pane,
aligned to the true-pixel boundaries of the downscaled image. The
toggle's dropdown arrow opens a small popup with a colour picker and
opacity slider so the grid stays visible over both dark and light art.
The same controls live under View ▸ Pixel grid / Grid color / Opacity
and the two menus stay in lockstep. The grid is view-only by default,
but the Export dialog has an **Include grid overlay** checkbox that
bakes the grid (using the same colour + opacity) into the upscaled-PNG
and SVG outputs; the true-resolution sprite, native Aseprite, plain
GIF, palette, and animated formats stay grid-free.

## Quick start

```bash
# Install (uv handles the venv and resolves dependencies from pyproject.toml)
uv sync

# Launch the GUI
uv run img2pxl
# or equivalently
uv run python -m img2pxl

# Run the tests
uv run pytest

# Headless smoke test — convert one image with default settings
uv run python -m img2pxl.core.pipeline --in path/to/photo.jpg --out out.png
```

## Build a standalone app

Produce double-clickable bundles that run without uv or a system Python.
PyInstaller is pulled in by a dedicated `packaging` extra (so plain
`uv sync` and `uv sync --extra dev` stay lean):

```bash
# 1. Install the build-only dependencies.
uv sync --extra packaging

# 2. Run the script for your platform.
./packaging/build_macos.sh        # → dist/img2pxl.app  +  dist/img2pxl-<version>.dmg
./packaging/build_linux.sh        # → dist/img2pxl-<version>-x86_64.AppImage
packaging\build_windows.ps1       # → dist\img2pxl\  +  dist\img2pxl-<version>-windows.zip
```

Bundles are unsigned, so the first launch will be slow on macOS
(Gatekeeper scan) and trigger SmartScreen on Windows. If you redistribute
the macOS `.dmg`, recipients can clear the quarantine flag with:

```bash
xattr -d com.apple.quarantine img2pxl-<version>.dmg
```

The version baked into every artifact name comes from
`img2pxl.__version__` in [src/img2pxl/\_\_init\_\_.py](src/img2pxl/__init__.py)
— bump that constant (and the matching one in `pyproject.toml`) before a
release.

Drop an app icon at `packaging/icons/img2pxl.{icns,ico,png}` and the
spec picks it up automatically — no script edits needed. See
[packaging/README.md](packaging/README.md) for the developer-facing
details and [ARCHITECTURE.md](ARCHITECTURE.md) § Packaging for the
hidden-imports / excludes rationale.

## Project layout

See [ARCHITECTURE.md](ARCHITECTURE.md) for the "why" behind the structure.
The short version:

- `src/img2pxl/core/` — pure-Python image pipeline (no Qt imports). Testable
  in isolation; reusable from a script.
- `src/img2pxl/io/` — file loaders and per-format exporters.
- `src/img2pxl/gui/` — PySide6 widgets, the controller that bridges widget
  state to the pipeline, and the worker thread that keeps the UI responsive.

## License

MIT — see [LICENSE](LICENSE). Copyright © 2026 digster.
