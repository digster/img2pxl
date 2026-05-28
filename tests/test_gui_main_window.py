"""Smoke tests for MainWindow's toolbar wiring.

These tests deliberately do not exercise the pipeline — they just confirm
that the toolbar shares its actions with the menu (so enabled state stays
in sync) and that the Export action enables once a result lands. The
pipeline itself is covered by tests/test_pipeline.py.
"""

from __future__ import annotations

from types import SimpleNamespace

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QToolBar

from img2pxl.gui.main_window import MainWindow


def _fake_result() -> SimpleNamespace:
    """A stand-in for ``PipelineResult`` with the attributes the main
    window's slots actually touch (``display`` is passed to the preview
    pane; the other slots ignore the payload).
    """
    img = Image.new("RGBA", (4, 4), (0, 0, 0, 255))
    return SimpleNamespace(
        true_resolution=img,
        display=img,
        elapsed_ms=0.0,
        color_count=1,
    )


def test_toolbar_has_open_and_export_actions(qtbot):
    """The toolbar must exist, expose both actions, and start with Export
    greyed out — proving the QAction is shared with the menu."""
    win = MainWindow()
    qtbot.addWidget(win)

    toolbars = win.findChildren(QToolBar)
    assert toolbars, "MainWindow should add a top toolbar"
    toolbar = toolbars[0]

    actions = toolbar.actions()
    assert win.open_action in actions
    assert win.export_action in actions

    # No image has been loaded yet → Export must be disabled.
    assert win.export_action.isEnabled() is False
    assert win.open_action.isEnabled() is True


# ----- Pixel-grid overlay -----------------------------------------------------


def test_grid_action_exists_and_starts_off(qtbot):
    """The grid action must be checkable, off by default, and bound to
    Ctrl+G. Two opacity sliders must be registered (one for the View
    menu, one for the toolbar popup) — proving the QWidgetAction-twin
    construction wired both menus."""
    win = MainWindow()
    qtbot.addWidget(win)

    assert win.grid_action.isCheckable()
    assert win.grid_action.isChecked() is False
    # Qt normalises the shortcut to "Ctrl+G" on all platforms (Cmd+G on
    # macOS still surfaces as Ctrl+G in QKeySequence's text form).
    assert win.grid_action.shortcut().toString() == "Ctrl+G"
    # Two registered sliders confirms both menus were built; the cross-
    # menu sync logic depends on this list being populated.
    assert len(win._opacity_sliders) == 2

    win.controller.shutdown()


def test_grid_state_after_result_with_upscale(qtbot):
    """Emitting a result whose ``display`` is 4× ``true_resolution``
    must push cell_size=4 to the scene; toggling the action then flips
    the visibility flag. We reach into the underscored scene state
    deliberately — matches the pragmatic style of test_palette_editor.py.
    """
    win = MainWindow()
    qtbot.addWidget(win)

    # Build a fake PipelineResult — the slots only touch the two image
    # fields, so SimpleNamespace is enough (matches _fake_result above).
    true_img = Image.new("RGB", (8, 8), (255, 0, 0))
    display_img = true_img.resize((32, 32), Image.Resampling.NEAREST)
    win.controller.result_ready.emit(SimpleNamespace(
        true_resolution=true_img,
        display=display_img,
        elapsed_ms=0.0,
        color_count=1,
    ))

    # display.width // true_res.width = 32 // 8 = 4.
    assert win.preview._right_scene._cell_size == 4
    # Action starts unchecked; flipping it must propagate to the scene.
    assert win.preview._right_scene._visible is False
    win.grid_action.setChecked(True)
    assert win.preview._right_scene._visible is True

    win.controller.shutdown()


def test_opacity_sliders_stay_in_lockstep(qtbot):
    """Dragging either slider must update the other and the scene's
    stored alpha — verifies the cross-menu sync via blockSignals."""
    win = MainWindow()
    qtbot.addWidget(win)

    # Both sliders exist and start at the default opacity.
    assert win._opacity_sliders[0].value() == win._grid_opacity
    assert win._opacity_sliders[1].value() == win._grid_opacity

    # Drive the first slider; the second must echo without bouncing
    # back through the slot (an infinite loop would hang qtbot).
    win._opacity_sliders[0].setValue(200)
    assert win._opacity_sliders[1].value() == 200
    assert win._grid_opacity == 200
    assert win.preview._right_scene._alpha == 200

    win.controller.shutdown()


def test_grid_action_toggles_on_toolbar_click(qtbot):
    """Clicking the toolbar's grid button must flip ``grid_action``.

    Regression test for a macOS-only bug where the toolbar grid widget
    was a single ``QToolButton`` with ``MenuButtonPopup`` mode — the
    whole button face opened the settings popup instead of toggling
    the action, so once the grid was on there was no way to turn it
    off from the toolbar. The fix uses ``toolbar.addAction(...)`` to
    let Qt own the button (gets the native checked-state highlight
    and correct click routing); this test locks that in.
    """
    win = MainWindow()
    qtbot.addWidget(win)

    toolbar = win.findChildren(QToolBar)[0]
    btn = toolbar.widgetForAction(win.grid_action)
    assert btn is not None, "grid_action should be exposed as a toolbar widget"

    # Click → on, click → off. If the toolbar button were routing to a
    # menu instead of the action (the old bug), neither click would
    # change ``isChecked()`` and both asserts below would fail.
    assert win.grid_action.isChecked() is False
    qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)
    assert win.grid_action.isChecked() is True
    qtbot.mouseClick(btn, Qt.MouseButton.LeftButton)
    assert win.grid_action.isChecked() is False

    win.controller.shutdown()


def test_export_action_enables_after_result(qtbot):
    """Emitting controller.result_ready must enable the Export action in
    both the menu and the toolbar (they share the same QAction instance)."""
    win = MainWindow()
    qtbot.addWidget(win)
    assert win.export_action.isEnabled() is False

    win.controller.result_ready.emit(_fake_result())

    assert win.export_action.isEnabled() is True

    win.controller.shutdown()
