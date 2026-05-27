"""Pipeline integration tests."""

from __future__ import annotations

from PIL import Image

from img2pxl.core.pipeline import Pipeline, PipelineResult


def test_default_pipeline_produces_two_outputs(gradient_32):
    result = Pipeline().run(gradient_32)
    assert isinstance(result, PipelineResult)
    # True-resolution is downscaled; display is the upscaled version.
    assert result.true_resolution.size[0] <= gradient_32.size[0]
    assert result.display.size[0] >= result.true_resolution.size[0]
    assert result.color_count > 0
    assert result.elapsed_ms >= 0


def test_pipeline_snapshot_roundtrips(gradient_32):
    p = Pipeline()
    p.downscale.params["target_size"] = 24
    p.quantize.params["num_colors"] = 4
    snap = p.snapshot()

    p2 = Pipeline()
    p2.apply_snapshot(snap)
    assert p2.downscale.params["target_size"] == 24
    assert p2.quantize.params["num_colors"] == 4


def test_pipeline_disabled_stages_pass_through(checker_8):
    # Disable every non-mandatory stage; we should get back essentially the
    # input image at its original size after just the upscale.
    p = Pipeline()
    for s in p.stages:
        s.enabled = False
    p.upscale.enabled = True
    result = p.run(checker_8)
    # NN upscale to display size; integer scale = 1024 // 8 = 128.
    assert result.true_resolution.size == checker_8.size
    assert result.display.size == (8 * 128, 8 * 128)


def test_pipeline_handles_non_rgb_input(checker_8):
    # Hand it a palette-mode image; pipeline should normalize internally.
    p_image = checker_8.convert("P")
    result = Pipeline().run(p_image)
    assert result.true_resolution.mode in ("RGB", "RGBA")


def test_pipeline_with_alpha_preserved(with_alpha_16):
    p = Pipeline()
    p.downscale.params["target_size"] = 8
    p.quantize.params["num_colors"] = 4
    result = p.run(with_alpha_16)
    assert result.true_resolution.mode == "RGBA"
