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

`io/loader.py` exposes two entry points:

- `load_image(path)` — returns the first frame of multi-frame inputs (with
  a warning); the legacy single-image contract the rest of the codebase
  has always relied on.
- `load_image_sequence(path)` — returns one normalized image per frame.
  Used by the GUI when the open dialog detects `n_frames > 1`, so animated
  GIFs and APNGs flow into the new animation pipeline.

After either entry point, every image is `RGB` or `RGBA`.

Each static exporter in `io/exporters/` exposes a single `write(image,
path, options)` function and is independently importable. **Animated**
exporters use the parallel `write_animated(frames, path, options)`
signature; the registry in `io/exporters/__init__.py` flags each entry
with an `is_animated` bool so the export dialog knows which signature to
call with. Adding a new format is "create one file, register it in the
exporters list" — no other file changes are required. The native
Aseprite writer (`io/exporters/aseprite.py`) is the most format-heavy
example: it builds a 1.3+ `.aseprite` document with a 128-byte header,
one frame header per cel, layer chunk emitted only on frame 0, embedded
new-palette chunk, and zlib-compressed RGBA cels — all in little-endian
byte order (in contrast to the big-endian `.ase` palette file from the
sibling `palette.py`).

## Animation pipeline

Animation reuses every existing stage; what changes is *orchestration*.

- **`Pipeline.run_sequence(frames, fixed_palette=…, progress=…)`** runs
  the same per-frame stages on every frame in turn. If `fixed_palette`
  is supplied, the quantize stage is temporarily forced into
  `method="palette"` for the call's duration (try/finally restores the
  user's original settings on exit), so every output frame snaps to the
  same colors. **Without this freeze, adaptive quantization picks a
  slightly different palette per frame and the output flickers.**
- **`core/animation.derive_global_palette(frames, …)`** builds the
  frozen palette: sample N evenly-spaced frames, LANCZOS-downscale to
  fit a fixed pixel budget, union them, run Pillow's MEDIANCUT once,
  return `(N, 3) uint8`.
- **Export concurrency.** The preview `Worker` (drop-old-jobs latest-
  wins semantics) is correct for live preview but wrong for export —
  dropping a frame would corrupt the output. `ExportDialog` instead
  spawns a dedicated `_AnimatedExportWorker` `QThread` per export with
  a progress bar. The worker builds a *fresh* `Pipeline` from the
  passed-in snapshot, so it is isolated from the preview pipeline that
  is still serving live UI updates.
- **Preview pane timeline.** `PreviewPane` gains a thin row under the
  two views — play button, scrubber, frame label. The pane stays
  presentation-only: it emits `frame_changed(idx)` and lets the
  controller decide what to render. The play timer also lives in the
  pane (UI timing belongs there, not in the controller).

## Custom palette editor

The palette picker grows an "Edit…" button that opens a modal
`PaletteEditorDialog`. The dialog mutates a local `(N, 3) uint8` array
— the same shape every other palette path in the codebase already
speaks — and on Accepted emits the existing `palette_changed` signal
that `ControlsPanel._on_palette_changed` already routes into
`stage.params["palette"]`. No new plumbing was needed downstream.

`io/exporters/palette.py` carries two parallel function families: the
existing `write_*(image, path)` (registry-callable) and new
`write_*_array(palette, path)` siblings used by the editor's "Save as…"
flow. The image-based functions delegate to the array variants, so byte-
identical output is guaranteed for the same color list. Adding a new
palette format is a one-file change with both signatures implemented in
one place.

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

## Packaging

We ship standalone bundles via PyInstaller, driven by a single
cross-platform spec at `packaging/img2pxl.spec`. The per-platform scripts
in `packaging/` only handle the post-PyInstaller wrapping (DMG creation
on macOS, ZIP on Windows, AppDir + appimagetool on Linux).

### Why one cross-platform `.spec` instead of three

The codebase has exactly one platform-specific code path (the macOS
toolbar styling tweak in `src/img2pxl/gui/main_window.py`). Forking the
spec across three files would invite slow drift as the dependency set
changes. The spec instead:

- Wraps the macOS-only `BUNDLE(...)` block in `if sys.platform == 'darwin'`.
- Resolves the per-platform icon via an `os.path.exists`-guarded path
  under `packaging/icons/`, so the spec is valid before any icon assets
  exist and starts using them the moment they're dropped in.

### Hidden imports — the why per scipy entry

PyInstaller's scipy hook is conservative. The spec pre-lists:

- `scipy.cluster.vq`, `scipy.spatial`, `scipy.spatial.ckdtree` — directly
  imported by `core/stages/quantize.py` (`kmeans2`, `cKDTree`). These are
  *required*; the rest are *defensive*.
- `scipy.special.cython_special`, `scipy._lib.array_api_compat[.numpy[.fft]]`,
  `scipy.sparse.csgraph._validation`, `scipy._cyutility` — submodules
  historically dropped by the hook in scipy 1.14+ frozen builds.

Adding extras is cheap (≪1 MB each); the alternative is a frozen-only
`ImportError` on a user's machine, which is the worst place to discover
the gap.

### The PySide6 exclude list (and the rule for editing it)

The spec excludes every PySide6 sub-module the codebase doesn't import —
QtWebEngine, QtMultimedia, QtCharts, QtQuick/QtQml, Qt3D*, QtPdf,
QtBluetooth, etc. This trims the bundle by ~80–120 MB.

**Rule when adding a feature that needs an excluded module** (e.g. SVG
rendering would need `QtSvg`, hitting a remote palette URL would need
`QtNetwork`): *remove the matching entry from the EXCLUDES list in the
spec AND add a one-liner to this section explaining why.* Skipping the
documentation step is how the list rots into a mystery.

### One-folder vs one-file

We use one-folder (`COLLECT(...)` not `--onefile`):

- Qt's plugin discovery on macOS misbehaves when binaries are re-extracted
  to a fresh temp dir on every launch.
- Cold-cache startup is noticeably faster.
- The `.dmg` / `.AppImage` wrapper hides the folder structure from users,
  so there is no UX downside.

### Version flow

Build scripts read `img2pxl.__version__` from `src/img2pxl/__init__.py:15`
via `uv run python -c`. The same value is declared in
`pyproject.toml:3`; both must be bumped together. A future
`scripts/bump_version.py` to keep them in lockstep is captured as a
follow-up — for now it's a manual two-line edit per release.

### Distribution scope

Current scripts target *unsigned* personal-use bundles. Code signing,
notarization, and the GitHub Actions matrix to build all three artifacts
on tag push are explicitly out of scope and deferred.
