"""Custom palette editor dialog.

A modal :class:`PaletteEditorDialog` that lets the user author a palette
in-app without round-tripping through GIMP/Aseprite. The dialog owns a
local ``list[tuple[int, int, int]]`` mirror of the palette while editing
and exposes the result as a contiguous ``(N, 3) uint8`` ``np.ndarray`` via
:meth:`result_palette` — which is the same shape every other palette path
in the codebase already speaks.

Design notes:

* Swatches are styled :class:`QFrame` instances in a :class:`QGridLayout`,
  8 columns wide. Click-to-select, double-click opens :class:`QColorDialog`.
  No DnD this round — arrow buttons handle reorder, which is enough for
  the common "move one color one slot" gesture and dramatically easier to
  test.
* Bounds: min 1 swatch (``QuantizeStage._palette_snap`` rejects empty
  arrays at :mod:`img2pxl.core.stages.quantize`), max 256 (matches GIF
  and Aseprite palette-chunk limits).
* "Duplicate from preset" **replaces** the working palette — pin this
  semantics in a test so it doesn't drift.
* Cancel discards the local edits; the picker only learns about the new
  palette when the dialog ends with ``Accepted``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from img2pxl.core.palettes import (
    PRESETS,
    get_preset,
    load_palette_file,
)
from img2pxl.io.exporters.palette import (
    write_ase_array,
    write_gpl_array,
    write_hex_array,
)


# Hard limits — see module docstring.
MIN_SWATCHES = 1
MAX_SWATCHES = 256

# Grid layout: a power-of-two width sorts cleanly onto the swatch widget at
# a "feels palette-y" density without forcing a horizontal scrollbar at
# typical dialog widths.
_GRID_COLS = 8
_SWATCH_PX = 28


class _SwatchTile(QFrame):
    """A single clickable color tile in the editor's grid.

    Emits :attr:`clicked` on single-click and :attr:`double_clicked` on
    double-click, both carrying the tile's index in the editor's palette.
    Two separate signals (rather than relying on Qt's default click + dbl-
    click sequence) keeps the dialog's selection logic free of timing
    races during tests.
    """

    clicked = Signal(int)
    double_clicked = Signal(int)

    def __init__(self, index: int, rgb: tuple[int, int, int], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._index = index
        # Initialize style-driving state *before* the first set_rgb call,
        # which transitively calls _apply_style and reads these fields.
        self._selected = False
        self._rgb: tuple[int, int, int] = (0, 0, 0)
        self._fill_css: str = ""
        self.setFixedSize(QSize(_SWATCH_PX, _SWATCH_PX))
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAutoFillBackground(True)
        self.set_rgb(rgb)

    def index(self) -> int:
        return self._index

    def set_rgb(self, rgb: tuple[int, int, int]) -> None:
        r, g, b = (int(v) & 0xFF for v in rgb)
        self._rgb = (r, g, b)
        # The border is set in set_selected; we only write the background
        # color here so the two style channels don't fight.
        self._fill_css = f"background-color: rgb({r}, {g}, {b});"
        self._apply_style()

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._apply_style()

    def _apply_style(self) -> None:
        border = "3px solid #ffffff" if self._selected else "1px solid #333333"
        self.setStyleSheet(f"QFrame {{ {self._fill_css} border: {border}; }}")

    # Qt event hooks ----------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._index)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(self._index)
        super().mouseDoubleClickEvent(event)


class PaletteEditorDialog(QDialog):
    """Modal editor for an ``(N, 3) uint8`` palette array."""

    def __init__(self, palette: np.ndarray, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit palette")
        self.setModal(True)

        # The editor uses a list-of-tuples mirror because mutation is much
        # cleaner (insert/pop/swap) than nudging numpy slices around. We
        # convert to ndarray once on result_palette().
        self._palette: list[tuple[int, int, int]] = [
            tuple(int(c) for c in row) for row in np.asarray(palette, dtype=np.uint8)
        ]
        if not self._palette:
            # Defensive: dialog opens with at least one swatch so the user
            # has something to click. Black is the safe default; the real
            # picker never passes empty in.
            self._palette = [(0, 0, 0)]

        self._selected_idx: int = 0
        self._tiles: list[_SwatchTile] = []

        self._build_ui()
        self._rebuild_grid()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def result_palette(self) -> np.ndarray:
        """Return the current palette as an ``(N, 3) uint8`` array."""
        return np.asarray(self._palette, dtype=np.uint8)

    # ------------------------------------------------------------------
    # UI scaffolding
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        # Top row: duplicate-from-preset + load-from-file.
        top = QHBoxLayout()
        top.addWidget(QLabel("Duplicate from preset:"))
        self._preset_combo = QComboBox()
        # A neutral first item so opening the combo doesn't auto-replace
        # the user's palette on the first preset change.
        self._preset_combo.addItem("—")
        self._preset_combo.addItems(PRESETS.keys())
        self._preset_combo.currentTextChanged.connect(self._on_preset_combo_changed)
        top.addWidget(self._preset_combo, 1)

        load_btn = QPushButton("Load .gpl / .hex…")
        load_btn.clicked.connect(self._on_load_clicked)
        top.addWidget(load_btn)
        root.addLayout(top)

        # Grid container — wrapped in its own widget so we can replace its
        # layout cheaply when the palette length changes.
        self._grid_host = QWidget()
        self._grid_layout = QGridLayout(self._grid_host)
        self._grid_layout.setSpacing(2)
        self._grid_layout.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self._grid_host)

        # Swatch operations row.
        ops = QHBoxLayout()
        self._add_btn = QPushButton("+ Add")
        self._add_btn.clicked.connect(lambda: self._on_add((0, 0, 0)))
        ops.addWidget(self._add_btn)

        self._edit_btn = QPushButton("Edit…")
        self._edit_btn.clicked.connect(self._on_edit_via_dialog)
        ops.addWidget(self._edit_btn)

        self._delete_btn = QPushButton("Delete")
        self._delete_btn.clicked.connect(self._on_delete)
        ops.addWidget(self._delete_btn)

        self._up_btn = QPushButton("↑")
        self._up_btn.clicked.connect(lambda: self._on_move(-1))
        ops.addWidget(self._up_btn)

        self._down_btn = QPushButton("↓")
        self._down_btn.clicked.connect(lambda: self._on_move(+1))
        ops.addWidget(self._down_btn)

        ops.addStretch(1)
        root.addLayout(ops)

        # Save row.
        save_row = QHBoxLayout()
        save_btn = QPushButton("Save palette as…")
        save_btn.clicked.connect(self._on_save_as)
        save_row.addWidget(save_btn)
        save_row.addStretch(1)
        root.addLayout(save_row)

        # Status line — updates to communicate counts / errors without a
        # full message box on every action.
        self._status = QLabel()
        root.addWidget(self._status)

        # OK / Cancel.
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    # ------------------------------------------------------------------
    # Grid rebuilding
    # ------------------------------------------------------------------

    def _rebuild_grid(self) -> None:
        """Tear down and reconstruct the swatch grid from ``self._palette``.

        Rebuilding wholesale is cheaper than tracking incremental insert/
        delete row+column moves, and the entire palette is <= 256 tiles so
        the rebuild cost is negligible.
        """
        # Wipe old widgets.
        for tile in self._tiles:
            tile.setParent(None)
            tile.deleteLater()
        self._tiles.clear()

        for i, rgb in enumerate(self._palette):
            tile = _SwatchTile(i, rgb)
            tile.clicked.connect(self._select)
            tile.double_clicked.connect(self._on_swatch_double_clicked)
            row, col = divmod(i, _GRID_COLS)
            self._grid_layout.addWidget(tile, row, col)
            self._tiles.append(tile)

        # Clamp selection into the new bounds.
        if self._selected_idx >= len(self._palette):
            self._selected_idx = max(0, len(self._palette) - 1)
        self._refresh_selection_styling()
        self._refresh_button_enabled_states()
        self._refresh_status()

    def _refresh_selection_styling(self) -> None:
        for i, tile in enumerate(self._tiles):
            tile.set_selected(i == self._selected_idx)

    def _refresh_button_enabled_states(self) -> None:
        n = len(self._palette)
        # Min/max bounds.
        self._add_btn.setEnabled(n < MAX_SWATCHES)
        self._delete_btn.setEnabled(n > MIN_SWATCHES)
        # Reorder only makes sense with >=2 swatches and not at the
        # respective end; we keep the buttons enabled at the boundaries
        # but their handler no-ops, which feels less twitchy than buttons
        # that constantly flicker between enabled/disabled during scrub.
        can_reorder = n >= 2
        self._up_btn.setEnabled(can_reorder)
        self._down_btn.setEnabled(can_reorder)
        # Edit makes sense iff there's at least one swatch (always true).
        self._edit_btn.setEnabled(n >= 1)

    def _refresh_status(self) -> None:
        self._status.setText(f"{len(self._palette)} color(s)")

    # ------------------------------------------------------------------
    # Slot handlers — kept as small, individually-testable methods so the
    # qtbot tests can drive them directly without simulating mouse clicks.
    # ------------------------------------------------------------------

    def _select(self, idx: int) -> None:
        if 0 <= idx < len(self._palette):
            self._selected_idx = idx
            self._refresh_selection_styling()

    def _on_swatch_double_clicked(self, idx: int) -> None:
        self._select(idx)
        self._on_edit_via_dialog()

    def _on_add(self, default: tuple[int, int, int] = (0, 0, 0)) -> None:
        if len(self._palette) >= MAX_SWATCHES:
            return
        self._palette.append(tuple(int(c) & 0xFF for c in default))
        self._selected_idx = len(self._palette) - 1
        self._rebuild_grid()

    def _on_delete(self) -> None:
        if len(self._palette) <= MIN_SWATCHES:
            return
        del self._palette[self._selected_idx]
        # Keep the selection on the swatch that took the deleted one's
        # spot, except at the end of the list where we step back one.
        self._selected_idx = min(self._selected_idx, len(self._palette) - 1)
        self._rebuild_grid()

    def _on_move(self, direction: int) -> None:
        """Reorder by swapping the selected swatch with its neighbour.

        ``direction`` is -1 (towards index 0, displayed as "↑") or +1
        (away from index 0, displayed as "↓"). At the array boundaries
        this is a silent no-op, which matches user expectation better than
        a wraparound.
        """
        if direction not in (-1, +1):
            return
        j = self._selected_idx + direction
        if not (0 <= j < len(self._palette)):
            return
        i = self._selected_idx
        self._palette[i], self._palette[j] = self._palette[j], self._palette[i]
        self._selected_idx = j
        self._rebuild_grid()

    def _set_color_at(self, idx: int, rgb: tuple[int, int, int]) -> None:
        """Programmatic color write. Used by both the color-dialog path
        and the test suite."""
        if not (0 <= idx < len(self._palette)):
            return
        self._palette[idx] = tuple(int(c) & 0xFF for c in rgb)
        # Update only the affected tile; no need to rebuild the grid.
        self._tiles[idx].set_rgb(self._palette[idx])

    def _on_edit_via_dialog(self) -> None:
        # The OS-native color dialog is modal and OS-themed; tests reach
        # _set_color_at directly so they never have to drive this path.
        if not self._palette:
            return
        current_r, current_g, current_b = self._palette[self._selected_idx]
        from PySide6.QtGui import QColor

        initial = QColor(current_r, current_g, current_b)
        chosen = QColorDialog.getColor(initial, self, "Pick swatch color")
        if not chosen.isValid():
            return
        self._set_color_at(
            self._selected_idx, (chosen.red(), chosen.green(), chosen.blue())
        )

    # ------------------------------------------------------------------
    # Preset / file ingestion
    # ------------------------------------------------------------------

    def _on_preset_combo_changed(self, name: str) -> None:
        if name == "—":
            return
        try:
            arr = get_preset(name)
        except KeyError as exc:  # pragma: no cover — combo only lists valid names
            QMessageBox.warning(self, "Unknown preset", str(exc))
            return
        self._duplicate_from_array(arr)
        # Reset the combo so the same preset can be re-applied next time.
        self._preset_combo.blockSignals(True)
        self._preset_combo.setCurrentText("—")
        self._preset_combo.blockSignals(False)

    def _duplicate_from_array(self, arr: np.ndarray) -> None:
        """**Replace** (not append) the working palette with the given array.

        The "duplicate from preset" wording implies the user wants to start
        a fresh palette based on the preset — append-semantics would feel
        wrong (you'd get e.g. PICO-8 + the previous garbage juxtaposed).
        """
        self._palette = [tuple(int(c) for c in row) for row in np.asarray(arr, dtype=np.uint8)]
        if not self._palette:
            self._palette = [(0, 0, 0)]
        self._selected_idx = 0
        self._rebuild_grid()

    def _on_load_clicked(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Load palette",
            str(Path.home()),
            "Palette files (*.gpl *.hex);;All files (*)",
        )
        if not path_str:
            return
        try:
            arr = load_palette_file(path_str)
        except Exception as exc:  # noqa: BLE001 — user-facing error surface
            QMessageBox.warning(self, "Could not load palette", str(exc))
            return
        # Loaded palettes follow the same "replace" semantics as presets —
        # if the user wants to mix two palettes they can save and re-load.
        self._duplicate_from_array(arr)

    # ------------------------------------------------------------------
    # Save flow
    # ------------------------------------------------------------------

    # Map file-dialog filter -> (extension, writer). Centralized so adding
    # a new format is a one-line change here.
    _SAVE_FILTERS: dict[str, tuple[str, "callable"]] = {  # type: ignore[type-arg]
        "GIMP palette (*.gpl)": (".gpl", write_gpl_array),
        "Plain hex (*.hex)": (".hex", write_hex_array),
        "Adobe Swatch Exchange (*.ase)": (".ase", write_ase_array),
    }

    def _on_save_as(self) -> None:
        # Build the joined filter string in a fixed order so the default
        # filter is always .gpl (most ubiquitous of the three).
        filter_str = ";;".join(self._SAVE_FILTERS.keys())
        path_str, chosen_filter = QFileDialog.getSaveFileName(
            self,
            "Save palette",
            str(Path.home() / "palette.gpl"),
            filter_str,
        )
        if not path_str:
            return
        ext, writer = self._SAVE_FILTERS.get(chosen_filter, (".gpl", write_gpl_array))
        path = Path(path_str)
        if path.suffix.lower() not in {".gpl", ".hex", ".ase"}:
            # User typed a name without extension; honor the filter choice.
            path = path.with_suffix(ext)
        try:
            writer(self.result_palette(), path)
        except Exception as exc:  # noqa: BLE001 — user-facing surface
            QMessageBox.warning(self, "Could not save palette", str(exc))
            return
        self._status.setText(f"Saved → {path.name}")
