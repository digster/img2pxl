"""Main window — assembles the controls dock, preview pane, and menu bar.

This module is the only place that knows about the *whole* widget tree.
Everything else is a self-contained widget that this file plugs together.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QMainWindow,
    QMessageBox,
    QStatusBar,
    QStyle,
)

from PIL import Image

from img2pxl.gui.controller import Controller
from img2pxl.gui.widgets.controls_panel import ControlsPanel
from img2pxl.gui.widgets.export_dialog import ExportDialog, ExportInputs
from img2pxl.gui.widgets.preview_pane import PreviewPane
from img2pxl.io.loader import load_image, load_image_sequence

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

        # ---- Menu bar + toolbar ------------------------------------------
        # Build the menu first so the QAction instances exist; the toolbar
        # then re-uses the same QActions so enabled state, shortcuts, and
        # triggers stay automatically synced between menu and toolbar.
        self._source_path: Path | None = None
        self._build_menu()
        self._build_toolbar()

        # ---- Wire signals ------------------------------------------------
        self.controls.params_changed.connect(self.controller.request_run)
        self.controller.result_ready.connect(self._on_result)
        self.controller.status_message.connect(
            lambda msg, timeout: self.statusBar().showMessage(msg, timeout)
        )
        # Enable the Export action (in both menu and toolbar) once we have
        # something exportable. The pre-existing QMessageBox guard in
        # _on_export() stays as a defense-in-depth fallback.
        self.controller.result_ready.connect(
            lambda _r: self.export_action.setEnabled(True)
        )
        # Animation wiring. The preview pane is presentation-only — it
        # exposes a frame_changed signal that the controller listens to,
        # and the controller calls back into the preview pane via the
        # sequence_loaded signal so the timeline shows/hides itself.
        self.preview.frame_changed.connect(self.controller.set_current_frame)
        self.controller.sequence_loaded.connect(self.preview.set_timeline)

    # ------------------------------------------------------------------
    # Menu actions
    # ------------------------------------------------------------------

    def _build_menu(self) -> None:
        # Actions are stored on ``self`` so the toolbar can re-use the same
        # QAction instances; Qt keeps every QAction's enabled state,
        # shortcut, tooltip, and triggered-signal in sync across every
        # widget it is attached to.
        style = self.style()

        self.open_action = QAction("&Open…", self)
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.setIcon(
            style.standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton)
        )
        self.open_action.setToolTip("Open image… (Ctrl+O)")
        self.open_action.triggered.connect(self._on_open)

        self.export_action = QAction("&Export…", self)
        self.export_action.setShortcut(QKeySequence("Ctrl+E"))
        self.export_action.setIcon(
            style.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton)
        )
        self.export_action.setToolTip("Export… (Ctrl+E)")
        # Greyed out until the pipeline has produced a result.
        self.export_action.setEnabled(False)
        self.export_action.triggered.connect(self._on_export)

        self.quit_action = QAction("&Quit", self)
        self.quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        self.quit_action.triggered.connect(self.close)

        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(self.open_action)
        file_menu.addAction(self.export_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

    def _build_toolbar(self) -> None:
        # The toolbar lives at the top of the main window and exposes the
        # two highest-frequency actions (Open, Export). Buttons share their
        # QAction with the File menu — see _build_menu() — so we never have
        # to duplicate enabled-state or shortcut wiring.
        toolbar = self.addToolBar("Main")
        toolbar.setObjectName("MainToolbar")  # silences Qt's state-save warning
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toolbar.addAction(self.open_action)
        toolbar.addAction(self.export_action)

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
            # Detect multi-frame vs single-frame inputs up front so we can
            # route to the right controller method. Opening the file twice
            # (once for n_frames probe, once for the real load) is cheap
            # — Pillow's open() is lazy and doesn't decode pixels.
            probe = Image.open(path_str)
            n_frames = getattr(probe, "n_frames", 1)
            if n_frames > 1:
                frames = load_image_sequence(path_str)
            else:
                frames = None
                image = load_image(path_str)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Could not open image", str(exc))
            return
        self._source_path = Path(path_str)
        # Briefly grey out Export while the pipeline processes the new
        # image; it re-enables when controller.result_ready fires.
        self.export_action.setEnabled(False)

        if frames is not None:
            # Animated input: preview shows frame 0, controller exposes
            # the full sequence to the export dialog later. The preview's
            # timeline is wired via sequence_loaded.
            self.preview.set_original(frames[0])
            self.controller.load_sequence(frames)
            self.setWindowTitle(
                f"img2pxl — {self._source_path.name} ({n_frames} frames)"
            )
        else:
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
        # For animated inputs, hand the dialog both the source frames and
        # a snapshot of the current pipeline params — its worker thread
        # will rebuild a fresh Pipeline and run the sequence with a
        # frozen global palette. The snapshot makes that thread-safe
        # against the live preview worker.
        source_frames = self.controller.current_frames()
        dlg = ExportDialog(
            ExportInputs(
                true_resolution=result.true_resolution,
                display=result.display,
                source_basename=self._source_path.stem,
                source_frames=source_frames,
                pipeline_snapshot=self.controller.pipeline.snapshot(),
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
