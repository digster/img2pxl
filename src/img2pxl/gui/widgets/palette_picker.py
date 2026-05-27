"""Palette picker widget.

A combo box of preset palettes plus a "Load .gpl / .hex…" button. Emits
``palette_changed`` whenever the selection changes, carrying the resolved
``(N, 3) uint8`` palette array.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QWidget,
)

from img2pxl.core.palettes import PRESETS, get_preset, load_palette_file

_CUSTOM_LABEL_PREFIX = "Custom: "


class PalettePicker(QWidget):
    """Pick a preset palette or load one from disk."""

    palette_changed = Signal(object)  # emits np.ndarray (N, 3) uint8

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._combo = QComboBox()
        self._combo.addItems(PRESETS.keys())
        self._combo.currentTextChanged.connect(self._on_preset_changed)

        load_btn = QPushButton("Load .gpl / .hex…")
        load_btn.clicked.connect(self._on_load_clicked)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("Palette"))
        layout.addWidget(self._combo, 1)
        layout.addWidget(load_btn)

        self._current_palette: np.ndarray = get_preset(self._combo.currentText())

    def current_palette(self) -> np.ndarray:
        return self._current_palette

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _on_preset_changed(self, name: str) -> None:
        if name.startswith(_CUSTOM_LABEL_PREFIX):
            # A previously-loaded custom palette is re-selected; we already
            # have its array cached in _current_palette.
            self.palette_changed.emit(self._current_palette)
            return
        self._current_palette = get_preset(name)
        self.palette_changed.emit(self._current_palette)

    def _on_load_clicked(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Load palette",
            str(Path.home()),
            "Palette files (*.gpl *.hex);;All files (*)",
        )
        if not path_str:
            return
        path = Path(path_str)
        try:
            palette = load_palette_file(path)
        except Exception as exc:  # noqa: BLE001 — user-facing message is fine here
            QMessageBox.warning(self, "Could not load palette", str(exc))
            return
        self._current_palette = palette

        # Add the new entry at the bottom of the dropdown and select it.
        label = f"{_CUSTOM_LABEL_PREFIX}{path.name} ({len(palette)})"
        self._combo.blockSignals(True)
        self._combo.addItem(label)
        self._combo.setCurrentText(label)
        self._combo.blockSignals(False)
        self.palette_changed.emit(self._current_palette)
