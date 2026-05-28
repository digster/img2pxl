"""Tests for IO loader and exporters.

We write each format, then either re-read it (PNG, GIF, .gpl, .hex) or
inspect the bytes (.ase, SVG) to confirm structural correctness.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np
from PIL import Image

from img2pxl.core.palettes import load_palette_file
from img2pxl.io.exporters import aseprite, gif, palette, png, svg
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


def test_png_upscale_with_grid_writes_lines(tmp_path: Path, checker_8):
    """Grid bake-in: passing ``grid=True`` should paint cell-boundary
    pixels in the requested colour. We use a fully-opaque red so the
    composite produces exact-red pixels we can identify with a simple
    pixel-value check (alpha blending would muddy the comparison).
    """
    out = tmp_path / "with_grid.png"
    # 8×8 checker × scale=4 → 32×32 PNG with cell boundaries at every
    # multiple of 4 (x = 0, 4, 8, …, 32).
    png.write_upscaled(checker_8, out, scale=4, grid=True, grid_color=(255, 0, 0, 255))
    reloaded = Image.open(out).convert("RGBA")
    px = reloaded.load()
    # Every grid column should be solid red along its length. Pick a
    # representative cell-edge column (x=4) and assert at least one
    # pixel on it is red — the line might be 1-px wide so we don't
    # demand the whole column, just evidence the line was drawn.
    red_on_x4 = any(px[4, y][:3] == (255, 0, 0) for y in range(reloaded.size[1]))
    assert red_on_x4, "expected at least one red pixel along the x=4 cell edge"
    # And the *interior* of a cell (x=2, y=2) must NOT be red — that
    # would mean the bake clobbered the image, not just the boundaries.
    interior = px[2, 2][:3]
    assert interior != (255, 0, 0), f"interior pixel was unexpectedly red: {interior}"


def test_png_upscale_grid_off_is_identical_to_baseline(tmp_path: Path, checker_8):
    """Default ``grid=False`` must yield byte-identical output to the
    pre-grid behaviour — confirms the new kwarg doesn't accidentally
    perturb the existing export path."""
    baseline = tmp_path / "baseline.png"
    with_kwarg = tmp_path / "explicit_off.png"
    png.write_upscaled(checker_8, baseline, scale=4)
    png.write_upscaled(checker_8, with_kwarg, scale=4, grid=False)
    assert baseline.read_bytes() == with_kwarg.read_bytes()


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


def test_svg_with_grid_emits_line_elements(tmp_path: Path, checker_8):
    """Grid bake-in for SVG: every cell boundary becomes one ``<line>``.

    An 8×8 image has 9 vertical boundaries (x=0..8) and 9 horizontal
    boundaries (y=0..8), so we expect exactly 18 lines. The colour and
    opacity are rendered as ``stroke="rgb(r,g,b)"`` + ``stroke-opacity``
    so we can grep for both.
    """
    out = tmp_path / "with_grid.svg"
    svg.write(
        checker_8, out, scale=8, grid=True, grid_color=(10, 20, 30, 128)
    )
    text = out.read_text()
    # 9 vertical + 9 horizontal = 18.
    assert text.count("<line ") == 18
    assert 'stroke="rgb(10,20,30)"' in text
    # 128/255 ≈ 0.502 — we format to 3 decimal places in the writer.
    assert 'stroke-opacity="0.502"' in text


def test_svg_without_grid_is_unchanged(tmp_path: Path, checker_8):
    """Default ``grid=False`` must produce no ``<line>`` elements —
    confirms the new kwarg leaves the existing rect-only output alone."""
    baseline = tmp_path / "no_grid.svg"
    svg.write(checker_8, baseline, scale=8)
    assert "<line " not in baseline.read_text()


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


# ----- Aseprite (.aseprite) ---------------------------------------------------
#
# All assertions are on raw bytes — we do not take a dependency on a third-
# party Aseprite reader. The format is little-endian throughout (unlike the
# big-endian .ase tests above), so we use struct with "<".


def _walk_aseprite_chunks(data: bytes) -> list[tuple[int, bytes]]:
    """Return ``[(chunk_type, body_bytes), ...]`` for the first frame.

    Body bytes exclude the 6-byte chunk header (4-byte size + 2-byte type),
    matching how the writer's ``_wrap_chunk`` slices things.
    """
    # File header is exactly 128 bytes; frame header is 16 bytes.
    frame_start = 128
    new_chunk_count = struct.unpack_from("<I", data, frame_start + 12)[0]
    chunks: list[tuple[int, bytes]] = []
    cursor = frame_start + 16
    for _ in range(new_chunk_count):
        chunk_size, chunk_type = struct.unpack_from("<IH", data, cursor)
        body = data[cursor + 6 : cursor + chunk_size]
        chunks.append((chunk_type, body))
        cursor += chunk_size
    return chunks


def test_aseprite_header_magic_and_dimensions(tmp_path: Path, checker_8):
    out = tmp_path / "x.aseprite"
    aseprite.write(checker_8, out)
    data = out.read_bytes()
    # File size DWORD at offset 0 must match the file's actual length —
    # this proves the post-build backfill happened.
    assert struct.unpack_from("<I", data, 0)[0] == len(data)
    assert struct.unpack_from("<H", data, 4)[0] == 0xA5E0   # magic
    assert struct.unpack_from("<H", data, 6)[0] == 1        # frames
    assert struct.unpack_from("<H", data, 8)[0] == 8        # width
    assert struct.unpack_from("<H", data, 10)[0] == 8       # height
    assert struct.unpack_from("<H", data, 12)[0] == 32      # color depth (RGBA)


def test_aseprite_frame_magic_and_chunk_count(tmp_path: Path, checker_8):
    out = tmp_path / "x.aseprite"
    aseprite.write(checker_8, out)
    data = out.read_bytes()
    assert struct.unpack_from("<H", data, 128 + 4)[0] == 0xF1FA  # frame magic
    # 3 chunks: new palette + layer + cel.
    assert struct.unpack_from("<I", data, 128 + 12)[0] == 3


def test_aseprite_palette_chunk_lists_unique_colors(tmp_path: Path, solid_red_16):
    out = tmp_path / "x.aseprite"
    aseprite.write(solid_red_16, out)
    chunks = _walk_aseprite_chunks(out.read_bytes())
    palette_body = next(body for typ, body in chunks if typ == 0x2019)
    new_size = struct.unpack_from("<I", palette_body, 0)[0]
    first = struct.unpack_from("<I", palette_body, 4)[0]
    last = struct.unpack_from("<I", palette_body, 8)[0]
    assert (new_size, first, last) == (1, 0, 0)
    # First palette entry sits after 20 bytes (size + first + last + 8 reserved).
    # Each entry is flags WORD (2) + RGBA (4) = 6 bytes.
    entry_flags = struct.unpack_from("<H", palette_body, 20)[0]
    r, g, b, a = struct.unpack_from("<BBBB", palette_body, 22)
    assert entry_flags == 0
    assert (r, g, b, a) == (200, 30, 30, 255)


def test_aseprite_cel_roundtrip_pixels(tmp_path: Path, gradient_32):
    """The load-bearing test: decompress the cel and compare to the source."""
    out = tmp_path / "x.aseprite"
    aseprite.write(gradient_32, out)
    chunks = _walk_aseprite_chunks(out.read_bytes())
    cel_body = next(body for typ, body in chunks if typ == 0x2005)
    # Cel header (before compressed data) is 20 bytes for the 1.3+ layout:
    # WORD layer_idx, SHORT x, SHORT y, BYTE opacity, WORD cel_type,
    # SHORT z_index, 5 reserved bytes, WORD width, WORD height.
    width = struct.unpack_from("<H", cel_body, 16)[0]
    height = struct.unpack_from("<H", cel_body, 18)[0]
    assert (width, height) == gradient_32.size
    decompressed = zlib.decompress(cel_body[20:])
    pixels = np.frombuffer(decompressed, dtype=np.uint8).reshape(height, width, 4)
    expected = np.asarray(gradient_32.convert("RGBA"), dtype=np.uint8)
    assert np.array_equal(pixels, expected)


def test_aseprite_alpha_survives_roundtrip(tmp_path: Path, with_alpha_16):
    out = tmp_path / "x.aseprite"
    aseprite.write(with_alpha_16, out)
    chunks = _walk_aseprite_chunks(out.read_bytes())
    cel_body = next(body for typ, body in chunks if typ == 0x2005)
    decompressed = zlib.decompress(cel_body[20:])
    pixels = np.frombuffer(decompressed, dtype=np.uint8).reshape(16, 16, 4)
    # The fixture clears alpha in the top-left 8×8 quadrant.
    assert (pixels[:8, :8, 3] == 0).all()
    assert (pixels[8:, 8:, 3] == 255).all()


def test_aseprite_one_pixel_image(tmp_path: Path, single_pixel):
    out = tmp_path / "x.aseprite"
    aseprite.write(single_pixel, out)
    data = out.read_bytes()
    assert struct.unpack_from("<H", data, 8)[0] == 1   # width
    assert struct.unpack_from("<H", data, 10)[0] == 1  # height
    chunks = _walk_aseprite_chunks(data)
    cel_body = next(body for typ, body in chunks if typ == 0x2005)
    decompressed = zlib.decompress(cel_body[20:])
    assert len(decompressed) == 4  # one RGBA pixel


def test_aseprite_empty_palette_image(tmp_path: Path):
    """Fully-transparent input yields an empty palette without underflow."""
    out = tmp_path / "x.aseprite"
    empty = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
    aseprite.write(empty, out)
    chunks = _walk_aseprite_chunks(out.read_bytes())
    palette_body = next(body for typ, body in chunks if typ == 0x2019)
    new_size = struct.unpack_from("<I", palette_body, 0)[0]
    last = struct.unpack_from("<I", palette_body, 8)[0]
    # last_index uses max(N-1, 0) so it stays a valid DWORD when N == 0.
    assert (new_size, last) == (0, 0)
    cel_body = next(body for typ, body in chunks if typ == 0x2005)
    decompressed = zlib.decompress(cel_body[20:])
    assert len(decompressed) == 4 * 4 * 4  # 4×4 pixels × 4 channels


def test_aseprite_large_palette(tmp_path: Path):
    """0x2019 has no 256-color cap — must not clamp."""
    # Build a 32×32 RGBA image with 1024 genuinely distinct visible colors
    # by packing each pixel's linear index into the low 10 bits split across
    # the RGB channels — each id maps to a unique (r, g, b) triplet.
    n = 1024
    ids = np.arange(n, dtype=np.uint32)
    r = (ids & 0xFF).astype(np.uint8)
    g = ((ids >> 8) & 0xFF).astype(np.uint8)
    b = np.zeros(n, dtype=np.uint8)
    alpha = np.full(n, 255, dtype=np.uint8)
    rgba = np.stack([r, g, b, alpha], axis=-1).reshape(32, 32, 4)
    out = tmp_path / "x.aseprite"
    aseprite.write(Image.fromarray(rgba, mode="RGBA"), out)
    chunks = _walk_aseprite_chunks(out.read_bytes())
    palette_body = next(body for typ, body in chunks if typ == 0x2019)
    new_size = struct.unpack_from("<I", palette_body, 0)[0]
    last = struct.unpack_from("<I", palette_body, 8)[0]
    assert new_size == n
    assert last == n - 1
