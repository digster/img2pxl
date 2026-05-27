"""img2pxl — convert images into pixel art via a configurable pipeline.

The top-level package is intentionally thin. Concrete functionality lives
under three sub-packages that are independent of each other in the import
graph:

- :mod:`img2pxl.core` — pure-Python image pipeline (no Qt dependency).
- :mod:`img2pxl.io`   — file loaders and per-format exporters.
- :mod:`img2pxl.gui`  — PySide6 widgets and the controller that drives the
                        pipeline from user input.

See :doc:`ARCHITECTURE.md` for the rationale behind this split.
"""

__version__ = "0.1.0"
