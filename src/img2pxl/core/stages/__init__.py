"""Pipeline stages.

Each stage is a small class implementing the :class:`Stage` protocol from
:mod:`img2pxl.core.stages.base`. The canonical execution order is hard-coded
in :mod:`img2pxl.core.pipeline`; this package only defines the building
blocks, not the order.
"""

from img2pxl.core.stages.base import Stage
from img2pxl.core.stages.dither import DitherStage
from img2pxl.core.stages.downscale import DownscaleStage, UpscaleStage
from img2pxl.core.stages.edges import EdgesStage
from img2pxl.core.stages.outline import OutlineStage
from img2pxl.core.stages.preprocess import PreprocessStage
from img2pxl.core.stages.quantize import QuantizeStage

__all__ = [
    "Stage",
    "PreprocessStage",
    "DownscaleStage",
    "QuantizeStage",
    "DitherStage",
    "EdgesStage",
    "OutlineStage",
    "UpscaleStage",
]
