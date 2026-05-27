"""Smoke tests for MainWindow's toolbar wiring.

These tests deliberately do not exercise the pipeline — they just confirm
that the toolbar shares its actions with the menu (so enabled state stays
in sync) and that the Export action enables once a result lands. The
pipeline itself is covered by tests/test_pipeline.py.
"""

from __future__ import annotations

from types import SimpleNamespace

from PIL import Image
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
