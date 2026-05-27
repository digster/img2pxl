"""Palette picker widget.

A combo box of preset palettes plus "Edit…" and "Load .gpl / .hex…"
buttons. Emits :attr:`palette_changed` whenever the selection changes,
carrying the resolved ``(N, 3) uint8`` palette array.

The Edit button hands the current palette to a modal
:class:`~img2pxl.gui.widgets.palette_editor.PaletteEditorDialog`. On
``Accepted`` the picker swallows the new array, surfaces it as a
``"Custom: edited (N)"`` combo entry (so re-selecting the preset later
doesn't silently overwrite the user's edits), and emits the standard
``palette_changed`` signal — the rest of the pipeline plumbing is
unchanged.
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
from img2pxl.gui.widgets.palette_editor import PaletteEditorDialog

_CUSTOM_LABEL_PREFIX = "Custom: "
# A stable label for editor-produced palettes. We re-use the same entry
# rather than spawning a new "edited (16)" / "edited (32)" entry every
# time so the dropdown doesn't grow without bound.
_EDITED_LABEL = "Custom: edited"


class PalettePicker(QWidget):
    """Pick a preset palette, edit one in-app, or load one from disk."""

    palette_changed = Signal(object)  # emits np.ndarray (N, 3) uint8

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._combo = QComboBox()
        self._combo.addItems(PRESETS.keys())
        self._combo.currentTextChanged.connect(self._on_preset_changed)

        edit_btn = QPushButton("Edit…")
        edit_btn.clicked.connect(self._on_edit_clicked)

        load_btn = QPushButton("Load .gpl / .hex…")
        load_btn.clicked.connect(self._on_load_clicked)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("Palette"))
        layout.addWidget(self._combo, 1)
        layout.addWidget(edit_btn)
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

    def _on_edit_clicked(self) -> None:
        """Open the modal editor with the currently active palette.

        The dialog mutates a local copy; only on Accepted do we adopt the
        result. Cancel leaves the picker untouched.
        """
        dialog = PaletteEditorDialog(self._current_palette.copy(), self)
        if dialog.exec() != PaletteEditorDialog.DialogCode.Accepted:
            return
        edited = dialog.result_palette()
        self._adopt_custom_palette(edited, label=f"{_EDITED_LABEL} ({len(edited)})")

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
        self._adopt_custom_palette(palette, label=f"{_CUSTOM_LABEL_PREFIX}{path.name} ({len(palette)})")

    # ------------------------------------------------------------------
    # Shared "absorb a non-preset palette" path
    # ------------------------------------------------------------------

    def _adopt_custom_palette(self, palette: np.ndarray, *, label: str) -> None:
        """Update the picker state, surface a custom entry, and emit.

        ``label`` is the combo entry's user-visible string. If the same
        label already exists (e.g. repeated edits via the editor) we re-
        select it in place rather than duplicating the entry — keeps the
        dropdown tidy.
        """
        self._current_palette = palette

        existing_idx = self._combo.findText(label)
        self._combo.blockSignals(True)
        if existing_idx == -1:
            self._combo.addItem(label)
        self._combo.setCurrentText(label)
        self._combo.blockSignals(False)
        self.palette_changed.emit(self._current_palette)
