"""PySide6 GUI layer.

This package is the only place where Qt imports are allowed. It depends on
:mod:`img2pxl.core` and :mod:`img2pxl.io`, but those packages must never
import anything from here — see ARCHITECTURE.md for the rationale.
"""
