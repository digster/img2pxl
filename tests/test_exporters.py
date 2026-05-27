"""Tests for IO loader and exporters.

We write each format, then either re-read it (PNG, GIF, .gpl, .hex) or
inspect the bytes (.ase, SVG) to confirm structural correctness.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from img2pxl.core.palettes import load_palette_file
from img2pxl.io.exporters import gif, palette, png, svg
from img2pxl.io.loader import load_image


# ----- Loader -----------------------------------------------------------------


def test_loader_normalizes_palette_mode(tmp_path: Path, checker_8):
    p = tmp_path / "checker.png"
    checker_8.convert("P").save(p)
    loaded = load_image(p)
    assert loaded.mode in ("RGB", "RGBA")
    assert loaded.size == checker_8.size


def test_loader_normalizes_grayscale(tmp_path: Path, checker_8):
    p = tmp_path / "gray.png"
    checker_8.convert("L").save(p)
    loaded = load_image(p)
    assert loaded.mode == "RGB"


def test_loader_takes_first_frame_of_animated_gif(tmp_path: Path):
    p = tmp_path / "anim.gif"
    frames = [
        Image.new("RGB", (4, 4), (255, 0, 0)),
        Image.new("RGB", (4, 4), (0, 255, 0)),
    ]
    frames[0].save(p, save_all=True, append_images=frames[1:], duration=50, loop=0)
    loaded = load_image(p)
    # We can't assert exact RGB after GIF palette quantization +
    # disposal/transparency, but two things must hold: we get back a
    # single-frame image at the right size and it isn't fully empty.
    assert loaded.size == (4, 4)
    assert getattr(loaded, "n_frames", 1) == 1
    # And there should be at least one non-fully-transparent pixel — i.e.
    # we actually read a frame and didn't just hand back the GIF's empty
    # disposal canvas.
    rgba = np.asarray(loaded.convert("RGBA"))
    assert rgba[..., 3].max() > 0


# ----- PNG exporters ----------------------------------------------------------


def test_png_true_resolution_roundtrip(tmp_path: Path, checker_8):
    out = tmp_path / "out.png"
    png.write_true_resolution(checker_8, out)
    reloaded = Image.open(out)
    assert reloaded.size == checker_8.size


def test_png_upscale_scales_dimensions(tmp_path: Path, checker_8):
    out = tmp_path / "out.png"
    png.write_upscaled(checker_8, out, scale=4)
    reloaded = Image.open(out)
    assert reloaded.size == (32, 32)


# ----- GIF exporters ----------------------------------------------------------


def test_gif_static_roundtrip(tmp_path: Path, gradient_32):
    out = tmp_path / "out.gif"
    gif.write_static(gradient_32, out)
    reloaded = Image.open(out)
    assert reloaded.size == gradient_32.size


def test_gif_animated_progressive_has_multiple_frames(tmp_path: Path, gradient_32):
    out = tmp_path / "anim.gif"
    gif.write_animated_progressive(gradient_32, out, frame_ms=50)
    reloaded = Image.open(out)
    # Count frames the explicit way.
    count = 0
    try:
        while True:
            reloaded.seek(count)
            count += 1
    except EOFError:
        pass
    assert count > 1


# ----- SVG --------------------------------------------------------------------


def test_svg_writes_expected_structure(tmp_path: Path, checker_8):
    out = tmp_path / "out.svg"
    svg.write(checker_8, out, scale=10)
    text = out.read_text()
    assert text.startswith("<svg")
    assert "viewBox=\"0 0 80 80\"" in text  # 8 * 10 = 80
    assert text.count("<rect") > 0


def test_svg_run_length_grouping_shrinks_solid_image(tmp_path: Path, solid_red_16):
    out = tmp_path / "solid.svg"
    svg.write(solid_red_16, out, scale=4)
    text = out.read_text()
    # A 16x16 solid image with horizontal run grouping should produce
    # exactly one <rect> per row (16 rects), not 256.
    assert text.count("<rect") == 16


# ----- Palette exporters ------------------------------------------------------


def test_gpl_roundtrip_through_palette_loader(tmp_path: Path, gradient_32):
    out = tmp_path / "p.gpl"
    palette.write_gpl(gradient_32, out)
    reloaded = load_palette_file(out)
    assert reloaded.shape[1] == 3
    assert len(reloaded) > 0


def test_hex_roundtrip_through_palette_loader(tmp_path: Path, gradient_32):
    out = tmp_path / "p.hex"
    palette.write_hex(gradient_32, out)
    reloaded = load_palette_file(out)
    assert reloaded.shape[1] == 3
    assert len(reloaded) > 0


def test_ase_has_correct_signature_and_block_count(tmp_path: Path, solid_red_16):
    out = tmp_path / "p.ase"
    palette.write_ase(solid_red_16, out)
    data = out.read_bytes()
    assert data[:4] == b"ASEF"
    # Version 1.0
    assert data[4:8] == b"\x00\x01\x00\x00"
    # solid_red_16 has exactly one unique color -> block count == 1.
    assert int.from_bytes(data[8:12], "big") == 1
