"""Main window — assembles the controls dock, preview pane, and menu bar.

This module is the only place that knows about the *whole* widget tree.
Everything else is a self-contained widget that this file plugs together.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QMainWindow,
    QMessageBox,
    QStatusBar,
)
from PySide6.QtCore import Qt

from img2pxl.gui.controller import Controller
from img2pxl.gui.widgets.controls_panel import ControlsPanel
from img2pxl.gui.widgets.export_dialog import ExportDialog, ExportInputs
from img2pxl.gui.widgets.preview_pane import PreviewPane
from img2pxl.io.loader import load_image

log = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("img2pxl")
        self.resize(1280, 800)

        # ---- Controller & worker -----------------------------------------
        self.controller = Controller(self)

        # ---- Central widget: side-by-side preview ------------------------
        self.preview = PreviewPane()
        self.setCentralWidget(self.preview)

        # ---- Left dock: controls -----------------------------------------
        self.controls = ControlsPanel(self.controller.pipeline)
        dock = QDockWidget("Pipeline", self)
        dock.setWidget(self.controls)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)

        # ---- Status bar --------------------------------------------------
        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage("Open an image to begin (File ▸ Open…)")

        # ---- Menu bar ----------------------------------------------------
        self._source_path: Path | None = None
        self._build_menu()

        # ---- Wire signals ------------------------------------------------
        self.controls.params_changed.connect(self.controller.request_run)
        self.controller.result_ready.connect(self._on_result)
        self.controller.status_message.connect(
            lambda msg, timeout: self.statusBar().showMessage(msg, timeout)
        )

    # ------------------------------------------------------------------
    # Menu actions
    # ------------------------------------------------------------------

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")

        open_act = QAction("&Open…", self)
        open_act.setShortcut(QKeySequence.StandardKey.Open)
        open_act.triggered.connect(self._on_open)
        file_menu.addAction(open_act)

        export_act = QAction("&Export…", self)
        export_act.setShortcut(QKeySequence("Ctrl+E"))
        export_act.triggered.connect(self._on_export)
        file_menu.addAction(export_act)

        file_menu.addSeparator()
        quit_act = QAction("&Quit", self)
        quit_act.setShortcut(QKeySequence.StandardKey.Quit)
        quit_act.triggered.connect(self.close)
        file_menu.addAction(quit_act)

    def _on_open(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Open image",
            str(Path.home()),
            "Images (*.png *.jpg *.jpeg *.bmp *.webp *.gif *.tiff);;All files (*)",
        )
        if not path_str:
            return
        try:
            image = load_image(path_str)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Could not open image", str(exc))
            return
        self._source_path = Path(path_str)
        self.preview.set_original(image)
        self.controller.load_image(image)
        self.setWindowTitle(f"img2pxl — {self._source_path.name}")

    def _on_export(self) -> None:
        result = self.controller.current_result()
        if result is None or self._source_path is None:
            QMessageBox.information(
                self, "Nothing to export", "Open an image first, then try again."
            )
            return
        dlg = ExportDialog(
            ExportInputs(
                true_resolution=result.true_resolution,
                display=result.display,
                source_basename=self._source_path.stem,
            ),
            self,
        )
        dlg.exec()

    # ------------------------------------------------------------------
    # Signal handlers
    # ------------------------------------------------------------------

    def _on_result(self, result) -> None:
        # We show the upscaled display image in the preview pane so the
        # user sees crunchy pixel-art instead of a tiny 64×64 thumbnail.
        self.preview.set_preview(result.display)

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 — Qt naming
        self.controller.shutdown()
        super().closeEvent(event)
