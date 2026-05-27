"""Tests for the custom palette editor dialog and its integration with
the :class:`PalettePicker`.

These deliberately avoid driving the OS-native :class:`QColorDialog` —
that path is modal, OS-themed, and brittle in CI. Instead we exercise
the dialog's internal mutation methods (``_on_add``, ``_set_color_at``,
``_on_delete``, ``_on_move``, ``_duplicate_from_array``) which the
real color-dialog handler also funnels through.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image  # noqa: F401  (kept for parity with fixture imports)

from img2pxl.core.palettes import load_palette_file
from img2pxl.gui.widgets.palette_editor import (
    MAX_SWATCHES,
    MIN_SWATCHES,
    PaletteEditorDialog,
)
from img2pxl.gui.widgets.palette_picker import PalettePicker


def _make_palette(colors: list[tuple[int, int, int]]) -> np.ndarray:
    return np.asarray(colors, dtype=np.uint8)


# ----------------------------------------------------------------------
# Round-trip / mutation
# ----------------------------------------------------------------------


def test_dialog_round_trips_palette(qtbot):
    """Accept with zero edits → result_palette equals the input array."""
    palette_in = _make_palette([(0, 0, 0), (255, 255, 255), (200, 30, 30)])
    dialog = PaletteEditorDialog(palette_in.copy())
    qtbot.addWidget(dialog)
    assert np.array_equal(dialog.result_palette(), palette_in)


def test_add_appends_swatch(qtbot):
    dialog = PaletteEditorDialog(_make_palette([(0, 0, 0)]))
    qtbot.addWidget(dialog)
    dialog._on_add((255, 0, 0))
    out = dialog.result_palette()
    assert out.shape == (2, 3)
    assert tuple(out[-1]) == (255, 0, 0)


def test_delete_drops_selected_swatch(qtbot):
    dialog = PaletteEditorDialog(_make_palette([(0, 0, 0), (10, 10, 10), (255, 0, 0)]))
    qtbot.addWidget(dialog)
    dialog._select(1)  # the (10,10,10) entry
    dialog._on_delete()
    out = dialog.result_palette()
    assert out.shape == (2, 3)
    assert tuple(out[0]) == (0, 0, 0)
    assert tuple(out[1]) == (255, 0, 0)


def test_set_color_at_updates_array_and_tile(qtbot):
    dialog = PaletteEditorDialog(_make_palette([(0, 0, 0), (10, 10, 10)]))
    qtbot.addWidget(dialog)
    dialog._set_color_at(1, (200, 100, 50))
    assert tuple(dialog.result_palette()[1]) == (200, 100, 50)
    # The tile widget itself should also reflect the new color.
    assert dialog._tiles[1]._rgb == (200, 100, 50)


def test_move_swaps_with_neighbour(qtbot):
    dialog = PaletteEditorDialog(_make_palette([(0, 0, 0), (255, 0, 0), (0, 255, 0)]))
    qtbot.addWidget(dialog)
    dialog._select(1)
    dialog._on_move(-1)  # swap (255,0,0) with the (0,0,0) above it
    out = dialog.result_palette()
    assert tuple(out[0]) == (255, 0, 0)
    assert tuple(out[1]) == (0, 0, 0)
    # Selection follows the moved swatch.
    assert dialog._selected_idx == 0


def test_move_at_boundary_is_noop(qtbot):
    dialog = PaletteEditorDialog(_make_palette([(0, 0, 0), (255, 0, 0)]))
    qtbot.addWidget(dialog)
    dialog._select(0)
    dialog._on_move(-1)  # already at top — must not wrap
    assert tuple(dialog.result_palette()[0]) == (0, 0, 0)


# ----------------------------------------------------------------------
# Bounds
# ----------------------------------------------------------------------


def test_delete_disabled_at_one(qtbot):
    dialog = PaletteEditorDialog(_make_palette([(0, 0, 0)]))
    qtbot.addWidget(dialog)
    assert len(dialog.result_palette()) == MIN_SWATCHES
    assert dialog._delete_btn.isEnabled() is False
    # Belt-and-braces: even calling _on_delete directly must not underflow.
    dialog._on_delete()
    assert len(dialog.result_palette()) == 1


def test_add_disabled_at_max(qtbot):
    big = _make_palette([(i, i, i) for i in range(MAX_SWATCHES)])
    dialog = PaletteEditorDialog(big)
    qtbot.addWidget(dialog)
    assert len(dialog.result_palette()) == MAX_SWATCHES
    assert dialog._add_btn.isEnabled() is False
    dialog._on_add((255, 255, 255))
    assert len(dialog.result_palette()) == MAX_SWATCHES  # unchanged


# ----------------------------------------------------------------------
# Preset duplication semantics — pin "replace, not append"
# ----------------------------------------------------------------------


def test_duplicate_from_array_replaces_palette(qtbot):
    dialog = PaletteEditorDialog(_make_palette([(0, 0, 0), (10, 10, 10), (20, 20, 20)]))
    qtbot.addWidget(dialog)
    replacement = _make_palette([(255, 0, 0), (0, 255, 0)])
    dialog._duplicate_from_array(replacement)
    out = dialog.result_palette()
    assert out.shape == (2, 3)
    assert tuple(out[0]) == (255, 0, 0)
    assert tuple(out[1]) == (0, 255, 0)


# ----------------------------------------------------------------------
# Save round-trip
# ----------------------------------------------------------------------


def test_save_palette_writes_gpl(qtbot, tmp_path: Path):
    """A saved .gpl must round-trip through load_palette_file unchanged."""
    palette_in = _make_palette([(0, 0, 0), (255, 0, 0), (0, 255, 0), (0, 0, 255)])
    dialog = PaletteEditorDialog(palette_in)
    qtbot.addWidget(dialog)
    # Drive the writer directly — the file dialog path is OS-themed and
    # not what we're testing. The _SAVE_FILTERS map is the single source
    # of truth for "filter → writer", so reach through it.
    out_path = tmp_path / "p.gpl"
    ext, writer = dialog._SAVE_FILTERS["GIMP palette (*.gpl)"]
    writer(dialog.result_palette(), out_path)

    reloaded = load_palette_file(out_path)
    assert np.array_equal(reloaded, palette_in)


def test_save_palette_writes_hex(qtbot, tmp_path: Path):
    palette_in = _make_palette([(1, 2, 3), (200, 100, 50)])
    dialog = PaletteEditorDialog(palette_in)
    qtbot.addWidget(dialog)
    out_path = tmp_path / "p.hex"
    _ext, writer = dialog._SAVE_FILTERS["Plain hex (*.hex)"]
    writer(dialog.result_palette(), out_path)
    reloaded = load_palette_file(out_path)
    assert np.array_equal(reloaded, palette_in)


# ----------------------------------------------------------------------
# Picker integration
# ----------------------------------------------------------------------


def test_picker_emits_after_editor_accept(qtbot):
    """Programmatically driving the editor and accepting must produce a
    ``palette_changed`` emission from the picker."""
    picker = PalettePicker()
    qtbot.addWidget(picker)

    # Build the editor exactly the way the picker does — the contract
    # we're testing is "edit → accept → adopt → emit".
    dialog = PaletteEditorDialog(picker.current_palette().copy(), picker)
    qtbot.addWidget(dialog)
    dialog._on_add((42, 42, 42))
    edited = dialog.result_palette()
    expected_label = f"Custom: edited ({len(edited)})"

    with qtbot.waitSignal(picker.palette_changed, timeout=1000) as blocker:
        picker._adopt_custom_palette(edited, label=expected_label)

    received = blocker.args[0]
    assert isinstance(received, np.ndarray)
    assert np.array_equal(received, edited)
    # And the combo now carries the new label as its selection.
    assert picker._combo.currentText() == expected_label


def test_picker_reuses_edited_entry(qtbot):
    """Repeated edits should not bloat the combo with stale 'Custom: edited (N)' rows."""
    picker = PalettePicker()
    qtbot.addWidget(picker)
    initial_count = picker._combo.count()

    arr = _make_palette([(0, 0, 0), (255, 0, 0)])
    picker._adopt_custom_palette(arr, label="Custom: edited (2)")
    picker._adopt_custom_palette(arr, label="Custom: edited (2)")  # same label
    assert picker._combo.count() == initial_count + 1
