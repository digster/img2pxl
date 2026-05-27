"""Pipeline orchestrator.

A ``Pipeline`` holds the seven stages in fixed canonical order, exposes a
flat ``params`` dict whose top-level keys are stage names, and produces two
outputs from a single ``run()`` call:

* ``true_resolution`` — the small image (e.g. 64×64) after all enabled
  pipeline steps. This is what you want when exporting a sprite.
* ``display`` — the same image upscaled with nearest-neighbor to a screen-
  friendly size. This is what the GUI shows in the preview pane and what
  you'd put on Twitter to show off the result.

The order is hard-coded; see ARCHITECTURE.md for the rationale. Stages can
be individually disabled by flipping ``stage.enabled``, which the GUI does
in response to per-stage checkboxes.

The module is also runnable as ``python -m img2pxl.core.pipeline --in X
--out Y`` for a quick headless smoke test of the whole stack.
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from img2pxl.core.stages import (
    DitherStage,
    DownscaleStage,
    EdgesStage,
    OutlineStage,
    PreprocessStage,
    QuantizeStage,
    Stage,
    UpscaleStage,
)


@dataclass
class PipelineResult:
    """Both outputs of one pipeline run, plus a few diagnostic numbers."""

    true_resolution: Image.Image  # the small, pixel-art-resolution image
    display: Image.Image          # the upscaled, hard-edged display image
    elapsed_ms: float             # wall-clock time of the run
    color_count: int              # number of unique RGB triplets in true_resolution


class Pipeline:
    """Holds the seven stages in canonical order and runs them."""

    def __init__(self) -> None:
        # Construction order == execution order. Don't reorder.
        self.preprocess = PreprocessStage(enabled=False)  # off by default; user opts in
        self.downscale  = DownscaleStage(enabled=True)
        self.quantize   = QuantizeStage(enabled=True)
        self.dither     = DitherStage(enabled=False)
        self.edges      = EdgesStage(enabled=False)
        self.outline    = OutlineStage(enabled=False)
        self.upscale    = UpscaleStage(enabled=True)

    # ------------------------------------------------------------------
    # Convenient accessors
    # ------------------------------------------------------------------

    @property
    def stages(self) -> list[Stage]:
        """All seven stages in canonical order."""
        return [
            self.preprocess,
            self.downscale,
            self.quantize,
            self.dither,
            self.edges,
            self.outline,
            self.upscale,
        ]

    @property
    def core_stages(self) -> list[Stage]:
        """All stages that touch the true-resolution image (everything but upscale)."""
        return self.stages[:-1]

    def stage_by_name(self, name: str) -> Stage:
        for s in self.stages:
            if s.name == name:
                return s
        raise KeyError(f"No stage named {name!r}")

    # ------------------------------------------------------------------
    # Snapshot / restore — used by the GUI worker to take an immutable
    # picture of the current settings before handing them across the
    # thread boundary.
    # ------------------------------------------------------------------

    def snapshot(self) -> dict[str, dict[str, Any]]:
        """Return ``{stage_name: {"enabled": bool, "params": dict}}``."""
        return {
            s.name: {"enabled": s.enabled, "params": dict(s.params)}
            for s in self.stages
        }

    def apply_snapshot(self, snap: dict[str, dict[str, Any]]) -> None:
        for name, payload in snap.items():
            stage = self.stage_by_name(name)
            stage.enabled = bool(payload.get("enabled", stage.enabled))
            stage.params.update(payload.get("params", {}))

    # ------------------------------------------------------------------
    # The run
    # ------------------------------------------------------------------

    def run(self, image: Image.Image) -> PipelineResult:
        start = time.perf_counter()

        # Normalize input mode. We accept anything Pillow can produce but
        # everything past this line is RGB or RGBA.
        img = image
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA" if "A" in img.mode else "RGB")

        # Run the core (non-upscale) stages on the input.
        for stage in self.core_stages:
            img = stage.run(img)

        true_res = img
        display = self.upscale.run(true_res) if self.upscale.enabled else true_res

        # Diagnostic: how many unique colors did we end up with? Useful for
        # the GUI status bar.
        try:
            arr = (true_res.convert("RGB") if true_res.mode != "RGB" else true_res).getcolors(maxcolors=2**24)
            color_count = len(arr) if arr is not None else 0
        except Exception:
            color_count = 0

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return PipelineResult(
            true_resolution=true_res,
            display=display,
            elapsed_ms=elapsed_ms,
            color_count=color_count,
        )


# ---------------------------------------------------------------------------
# Headless CLI smoke test: python -m img2pxl.core.pipeline --in X --out Y
# ---------------------------------------------------------------------------


def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="img2pxl.core.pipeline",
        description="Headless pipeline smoke test (writes the upscaled display image).",
    )
    p.add_argument("--in", dest="input_path", required=True, type=Path, help="Input image path")
    p.add_argument("--out", dest="output_path", required=True, type=Path, help="Output PNG path")
    p.add_argument("--size", dest="size", type=int, default=64, help="Downscale target (longest side)")
    p.add_argument("--colors", dest="colors", type=int, default=16, help="Number of palette colors")
    return p


def _main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)

    image = Image.open(args.input_path)
    pipe = Pipeline()
    pipe.downscale.params["target_size"] = args.size
    pipe.quantize.params["num_colors"] = args.colors
    result = pipe.run(image)

    args.output_path.parent.mkdir(parents=True, exist_ok=True)
    result.display.save(args.output_path)
    print(
        f"ok: wrote {args.output_path} "
        f"({result.true_resolution.size[0]}x{result.true_resolution.size[1]} "
        f"-> {result.display.size[0]}x{result.display.size[1]}, "
        f"{result.color_count} colors, {result.elapsed_ms:.1f} ms)"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(_main())
