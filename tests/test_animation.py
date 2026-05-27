"""Headless animation tests.

These prove the load-bearing properties of the animation pipeline without
depending on any Pillow animated-GIF / APNG round-trip quirks:

1. ``Pipeline.run_sequence`` with a frozen palette emits frames whose
   pixels are strictly a subset of the palette — i.e. **no per-frame
   palette drift**, which is what causes visible flicker.
2. After ``run_sequence`` returns (success or failure), the quantize
   stage's ``params`` are restored to whatever they were on entry — so
   the next live-preview ``run()`` doesn't get hijacked by export
   settings.
3. ``derive_global_palette`` returns a contiguous ``(N, 3) uint8``
   array with at most ``num_colors`` rows.
4. Multi-frame Aseprite documents carry the right frame count and the
   right number of ``F1FA`` frame magics inside.
5. Multi-frame loader returns one image per source frame and each is
   detached from the underlying file cursor.
"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
from PIL import Image

from img2pxl.core.animation import derive_global_palette
from img2pxl.core.pipeline import Pipeline
from img2pxl.io.exporters import aseprite, gif, png
from img2pxl.io.loader import load_image_sequence


# ----------------------------------------------------------------------
# Pipeline.run_sequence
# ----------------------------------------------------------------------


def test_run_sequence_with_fixed_palette_yields_only_palette_colors() -> None:
    """Every output frame must contain only colors from the frozen palette."""
    pipe = Pipeline()
    frames = [
        Image.new("RGB", (8, 8), c)
        for c in [(200, 0, 0), (0, 200, 0), (0, 0, 200)]
    ]
    palette = np.array([[255, 0, 0], [0, 255, 0], [0, 0, 255]], dtype=np.uint8)

    results = pipe.run_sequence(frames, fixed_palette=palette)
    assert len(results) == 3

    palette_set = {tuple(int(c) for c in row) for row in palette}
    for r in results:
        arr = np.asarray(r.true_resolution.convert("RGB")).reshape(-1, 3)
        observed = {tuple(int(c) for c in px) for px in np.unique(arr, axis=0)}
        # Every output pixel must come from the frozen palette → no
        # per-frame palette drift.
        assert observed.issubset(palette_set), f"frame leaked: {observed - palette_set}"


def test_run_sequence_restores_quantize_params() -> None:
    """After the call, the quantize stage's settings must be back to normal."""
    pipe = Pipeline()
    # Pre-set distinct sentinels so we can spot any leakage.
    pipe.quantize.params["method"] = "median_cut"
    pipe.quantize.params["num_colors"] = 7
    pipe.quantize.params["palette"] = None
    saved = dict(pipe.quantize.params)

    frames = [Image.new("RGB", (4, 4), (200, 50, 50))]
    palette = np.array([[255, 0, 0], [0, 0, 255]], dtype=np.uint8)
    pipe.run_sequence(frames, fixed_palette=palette)

    # method and num_colors must be exactly restored. palette is either
    # back to None (was None on entry) or back to a saved value.
    assert pipe.quantize.params["method"] == saved["method"]
    assert pipe.quantize.params["num_colors"] == saved["num_colors"]
    assert pipe.quantize.params["palette"] is saved["palette"]


def test_run_sequence_restores_quantize_params_on_failure() -> None:
    """try/finally must restore params even if a frame raises."""
    pipe = Pipeline()
    pipe.quantize.params["method"] = "median_cut"
    pipe.quantize.params["num_colors"] = 7

    # Frames must all share dimensions for downstream stages — but
    # ``run`` itself happily accepts whatever size, so we engineer the
    # failure differently: pass a malformed palette to trigger the
    # input-validation raise inside run_sequence.
    bad_palette = np.array([[0, 0]], dtype=np.uint8)  # wrong shape
    try:
        pipe.run_sequence([Image.new("RGB", (4, 4))], fixed_palette=bad_palette)
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError on malformed fixed_palette")

    # The pre-call values must still be intact.
    assert pipe.quantize.params["method"] == "median_cut"
    assert pipe.quantize.params["num_colors"] == 7


def test_run_sequence_progress_callback_fires_per_frame() -> None:
    pipe = Pipeline()
    frames = [Image.new("RGB", (4, 4), c) for c in [(10, 10, 10), (20, 20, 20)]]
    palette = np.array([[0, 0, 0], [255, 255, 255]], dtype=np.uint8)
    seen: list[tuple[int, int]] = []
    pipe.run_sequence(frames, fixed_palette=palette, progress=lambda d, t: seen.append((d, t)))
    assert seen == [(1, 2), (2, 2)]


def test_run_sequence_empty_input() -> None:
    pipe = Pipeline()
    assert pipe.run_sequence([]) == []


# ----------------------------------------------------------------------
# derive_global_palette
# ----------------------------------------------------------------------


def test_derive_global_palette_shape_and_dtype() -> None:
    frames = [Image.new("RGB", (16, 16), c) for c in [(255, 0, 0), (0, 255, 0), (0, 0, 255)]]
    palette = derive_global_palette(frames, num_colors=8, sample_count=3)
    assert palette.dtype == np.uint8
    assert palette.ndim == 2
    assert palette.shape[1] == 3
    # Trivial inputs (3 solid colors) won't fill 8 slots — we must not
    # over-report the size.
    assert palette.shape[0] <= 8


def test_derive_global_palette_clamps_num_colors() -> None:
    frames = [Image.new("RGB", (4, 4), (100, 100, 100))]
    # Asking for 0 or 9999 must not raise — they must clamp into [1, 256].
    p_low = derive_global_palette(frames, num_colors=0, sample_count=1)
    p_high = derive_global_palette(frames, num_colors=9999, sample_count=1)
    assert 1 <= p_low.shape[0] <= 1
    assert p_high.shape[0] <= 256


def test_derive_global_palette_includes_colors_from_all_frames() -> None:
    """A frame's dominant color should be representable in the global palette."""
    frames = [
        Image.new("RGB", (8, 8), (255, 0, 0)),
        Image.new("RGB", (8, 8), (0, 255, 0)),
        Image.new("RGB", (8, 8), (0, 0, 255)),
    ]
    palette = derive_global_palette(frames, num_colors=8, sample_count=3)
    # Every frame's solid color must have a close neighbour in the palette
    # (we don't insist on exact match because median-cut may shift values
    # slightly — but the closest distance should be small).
    palette_arr = palette.astype(np.int32)
    for target in [(255, 0, 0), (0, 255, 0), (0, 0, 255)]:
        diffs = np.abs(palette_arr - np.array(target, dtype=np.int32)).sum(axis=1)
        assert diffs.min() <= 60, f"no close palette entry for {target}; got {palette_arr}"


# ----------------------------------------------------------------------
# Aseprite animated writer
# ----------------------------------------------------------------------


def test_aseprite_animated_writes_correct_frame_count(tmp_path: Path) -> None:
    frames = [Image.new("RGBA", (4, 4), (r, 0, 0, 255)) for r in (50, 100, 150)]
    out = tmp_path / "anim.aseprite"
    aseprite.write_animated(frames, out, frame_ms=120)
    data = out.read_bytes()
    # File size DWORD must match.
    assert struct.unpack_from("<I", data, 0)[0] == len(data)
    # Header frame count.
    assert struct.unpack_from("<H", data, 6)[0] == 3
    # The file must contain exactly three F1FA frame magics. Searching
    # the byte string is enough — the magic is rare and the spec
    # guarantees frame headers contain it as the first WORD after the
    # frame size DWORD.
    assert data.count(struct.pack("<H", 0xF1FA)) == 3


def test_aseprite_animated_rejects_size_mismatch(tmp_path: Path) -> None:
    frames = [
        Image.new("RGBA", (4, 4), (255, 0, 0, 255)),
        Image.new("RGBA", (8, 4), (0, 255, 0, 255)),  # different width
    ]
    out = tmp_path / "anim.aseprite"
    try:
        aseprite.write_animated(frames, out)
    except ValueError as exc:
        assert "size" in str(exc).lower()
        return
    raise AssertionError("expected ValueError for size-mismatched frames")


def test_aseprite_animated_per_frame_durations(tmp_path: Path) -> None:
    frames = [Image.new("RGBA", (4, 4), (255, 0, 0, 255))] * 3
    out = tmp_path / "anim.aseprite"
    aseprite.write_animated(frames, out, frame_ms=[100, 200, 300])
    data = out.read_bytes()

    # Walk frames and read their duration (offset +8 within each frame
    # header). We rely on the frame_size DWORD at the start of each
    # frame header to advance the cursor.
    cursor = 128  # past file header
    durations: list[int] = []
    for _ in range(3):
        frame_size = struct.unpack_from("<I", data, cursor)[0]
        durations.append(struct.unpack_from("<H", data, cursor + 8)[0])
        cursor += frame_size
    assert durations == [100, 200, 300]


# ----------------------------------------------------------------------
# Multi-frame loader
# ----------------------------------------------------------------------


def test_load_image_sequence_returns_all_frames(tmp_path: Path) -> None:
    path = tmp_path / "anim.gif"
    frames = [Image.new("RGB", (8, 8), c) for c in [(255, 0, 0), (0, 255, 0), (0, 0, 255)]]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=50, loop=0)

    loaded = load_image_sequence(path)
    assert len(loaded) == 3
    for f in loaded:
        assert f.size == (8, 8)
        assert f.mode in ("RGB", "RGBA")
    # Each loaded frame must be independent — mutating one's pixel buffer
    # must not affect another (Pillow's ImageSequence cursor trap).
    np_first = np.asarray(loaded[0].convert("RGB"))
    np_last = np.asarray(loaded[-1].convert("RGB"))
    # The first and last frames started as different colors; after GIF
    # quantization they may shift slightly but they should still differ.
    assert not np.array_equal(np_first, np_last), "frames share buffer with cursor"


def test_load_image_sequence_single_frame_input(tmp_path: Path) -> None:
    """Single-frame inputs should still go through the same code path cleanly."""
    path = tmp_path / "still.png"
    Image.new("RGB", (8, 8), (123, 45, 67)).save(path)
    loaded = load_image_sequence(path)
    assert len(loaded) == 1
    assert loaded[0].mode == "RGB"


# ----------------------------------------------------------------------
# Animated GIF + APNG smoke
# ----------------------------------------------------------------------


def test_gif_animated_real_has_correct_frame_count(tmp_path: Path) -> None:
    frames = [Image.new("RGB", (4, 4), c) for c in [(255, 0, 0), (0, 255, 0), (0, 0, 255)]]
    out = tmp_path / "anim.gif"
    gif.write_animated_real(frames, out, frame_ms=80)
    reloaded = Image.open(out)
    # Count via seek/EOFError — Pillow's most-portable frame counter.
    n = 0
    try:
        while True:
            reloaded.seek(n)
            n += 1
    except EOFError:
        pass
    assert n == 3


def test_apng_animated_has_correct_frame_count(tmp_path: Path) -> None:
    frames = [Image.new("RGB", (4, 4), c) for c in [(255, 0, 0), (0, 255, 0), (0, 0, 255)]]
    out = tmp_path / "anim.png"
    png.write_animated(frames, out, frame_ms=80)
    reloaded = Image.open(out)
    assert getattr(reloaded, "n_frames", 1) == 3
