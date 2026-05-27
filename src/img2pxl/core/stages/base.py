"""``Stage`` base class shared by every pipeline step.

A stage is a tiny three-attribute object:

* ``enabled`` — a boolean that the GUI's per-stage checkbox drives.
* ``params``  — a dict of stage-specific settings (slider/dropdown values).
* ``apply()`` — a pure function ``PIL.Image -> PIL.Image`` that performs the
  actual work when ``enabled`` is true.

We deliberately keep this very lightweight (no metaclasses, no dataclass
inheritance gymnastics) because the pipeline calls ``apply`` on every
parameter change and we want the per-stage overhead to be a single Python
attribute read.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from PIL import Image


class Stage(ABC):
    """Abstract base for every pipeline stage."""

    #: Human-readable identifier (used as a dict key in pipeline params and
    #: as the title of the corresponding GUI group box).
    name: str = "stage"

    def __init__(self, enabled: bool = True, **params: Any) -> None:
        self.enabled: bool = enabled
        self.params: dict[str, Any] = {**self.default_params(), **params}

    # ------------------------------------------------------------------
    # Subclass contract
    # ------------------------------------------------------------------

    @classmethod
    def default_params(cls) -> dict[str, Any]:
        """Return the parameter dict the stage should start with.

        Override in subclasses. Used by the GUI to build widgets with the
        right initial values and by tests to construct stages without
        having to know every setting.
        """
        return {}

    @abstractmethod
    def apply(self, image: Image.Image) -> Image.Image:
        """Run the stage. Must return a new image (no in-place mutation)."""

    # ------------------------------------------------------------------
    # Convenience
    # ------------------------------------------------------------------

    def run(self, image: Image.Image) -> Image.Image:
        """Apply the stage if enabled, otherwise pass the image through."""
        if not self.enabled:
            return image
        return self.apply(image)

    def __repr__(self) -> str:  # pragma: no cover — debug aid
        return f"<{type(self).__name__} enabled={self.enabled} params={self.params}>"
