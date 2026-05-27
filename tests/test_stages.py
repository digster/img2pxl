"""Tests for individual pipeline stages.

We test each stage in isolation against the small fixtures from conftest.
Integration coverage (the full pipeline) lives in test_pipeline.py.
"""

from __future__ import annotations

import numpy as np
from PIL import Image

from img2pxl.core.palettes import get_preset
from img2pxl.core.stages import (
    DitherStage,
    DownscaleStage,
    EdgesStage,
    OutlineStage,
    PreprocessStage,
    QuantizeStage,
    UpscaleStage,
)


# ----- PreprocessStage --------------------------------------------------------


def test_preprocess_identity_when_all_defaults(gradient_32):
    # Default params are no-ops; the output should match the input exactly.
    out = PreprocessStage().apply(gradient_32)
    assert np.array_equal(np.asarray(out), np.asarray(gradient_32))


def test_preprocess_contrast_boost_increases_range(gradient_32):
    out = PreprocessStage(contrast=2.0).apply(gradient_32)
    src = np.asarray(gradient_32, dtype=np.int32)
    dst = np.asarray(out, dtype=np.int32)
    assert dst.std() > src.std()


# ----- DownscaleStage ---------------------------------------------------------


def test_downscale_changes_size(gradient_32):
    out = DownscaleStage(target_size=16).apply(gradient_32)
    assert out.size == (16, 16)


def test_downscale_preserves_aspect(gradient_32):
    # 32x32 -> target 8 along longest side -> 8x8.
    out = DownscaleStage(target_size=8).apply(gradient_32)
    assert out.size == (8, 8)


def test_downscale_noop_when_target_larger_than_source(checker_8):
    # If the requested grid is larger than the input, we should pass the
    # image through unchanged rather than upscale it before the upscale stage.
    out = DownscaleStage(target_size=64).apply(checker_8)
    assert out.size == checker_8.size


def test_downscale_single_pixel(single_pixel):
    out = DownscaleStage(target_size=1).apply(single_pixel)
    assert out.size == (1, 1)


def test_downscale_preserves_alpha(with_alpha_16):
    out = DownscaleStage(target_size=8).apply(with_alpha_16)
    assert out.mode == "RGBA"
    assert out.size == (8, 8)


def test_downscale_gamma_off_uses_lanczos(gradient_32):
    # Just exercises the non-gamma branch — shape and mode are enough.
    out = DownscaleStage(target_size=16, gamma_correct=False).apply(gradient_32)
    assert out.size == (16, 16)
    assert out.mode == "RGB"


# ----- UpscaleStage -----------------------------------------------------------


def test_upscale_uses_integer_scale(checker_8):
    out = UpscaleStage(display_size=64).apply(checker_8)
    # Integer scale = 8 (64 / 8); checker should still be visible at that
    # scale and the result should be 64x64.
    assert out.size == (64, 64)
    arr = np.asarray(out)
    # The first 8×8 block should be uniform (the upscale preserves
    # nearest-neighbor exactly).
    first_block = arr[:8, :8]
    assert (first_block == first_block[0, 0]).all()


# ----- QuantizeStage ----------------------------------------------------------


def test_quantize_median_cut_reduces_colors(gradient_32):
    out = QuantizeStage(method="median_cut", num_colors=8).apply(gradient_32)
    colors = out.convert("RGB").getcolors(maxcolors=256)
    assert colors is not None
    assert len(colors) <= 8


def test_quantize_kmeans_handles_more_colors_than_image(solid_red_16):
    # The image has only one unique color; k-means with N=4 should not crash.
    out = QuantizeStage(method="kmeans", num_colors=4).apply(solid_red_16)
    assert out.size == solid_red_16.size


def test_quantize_palette_snap(gradient_32):
    palette = get_preset("Game Boy DMG (4)")
    out = QuantizeStage(method="palette", palette=palette).apply(gradient_32)
    out_colors = {tuple(c) for c in np.asarray(out).reshape(-1, 3)}
    palette_colors = {tuple(c) for c in palette}
    assert out_colors.issubset(palette_colors)


def test_quantize_palette_of_one(gradient_32):
    palette = np.array([[200, 30, 30]], dtype=np.uint8)
    out = QuantizeStage(method="palette", palette=palette).apply(gradient_32)
    arr = np.asarray(out).reshape(-1, 3)
    assert (arr == palette[0]).all()


def test_quantize_posterize(gradient_32):
    # Posterize 2 bits per channel = 2^(3*2) = 64 distinct possible colors.
    out = QuantizeStage(method="posterize", posterize_bits=2).apply(gradient_32)
    colors = out.convert("RGB").getcolors(maxcolors=512)
    assert colors is not None
    assert len(colors) <= 64


# ----- DitherStage ------------------------------------------------------------


def test_dither_bayer_with_explicit_palette(gradient_32):
    palette = get_preset("Game Boy DMG (4)")
    out = DitherStage(method="bayer", bayer_size=4, palette=palette).apply(gradient_32)
    out_colors = {tuple(c) for c in np.asarray(out).reshape(-1, 3)}
    palette_colors = {tuple(c) for c in palette}
    assert out_colors.issubset(palette_colors)


def test_dither_floyd_steinberg_runs(gradient_32):
    # Just exercise the Pillow path; we mostly care it doesn't crash.
    out = DitherStage(method="floyd_steinberg").apply(gradient_32)
    assert out.size == gradient_32.size


# ----- EdgesStage / OutlineStage ----------------------------------------------


def test_edges_darkens_high_contrast_borders(checker_8):
    # Sobel on a hard-edge checker should mark many pixels as edges.
    out = EdgesStage(threshold=0.1, darken=0.0).apply(checker_8)
    src = np.asarray(checker_8, dtype=np.int32)
    dst = np.asarray(out, dtype=np.int32)
    assert dst.sum() < src.sum()  # some pixels were darkened


def test_edges_uniform_image_unchanged(solid_red_16):
    out = EdgesStage().apply(solid_red_16)
    assert np.array_equal(np.asarray(out), np.asarray(solid_red_16))


def test_outline_marks_color_boundaries(checker_8):
    out = OutlineStage(darken=0.0).apply(checker_8)
    # On a checker every pixel borders a different color, so every pixel
    # should be darkened to black.
    assert (np.asarray(out) == 0).all()


def test_outline_uniform_image_unchanged(solid_red_16):
    out = OutlineStage().apply(solid_red_16)
    assert np.array_equal(np.asarray(out), np.asarray(solid_red_16))
