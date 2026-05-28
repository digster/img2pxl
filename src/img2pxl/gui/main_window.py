"""Main window — assembles the controls dock, preview pane, and menu bar.

This module is the only place that knows about the *whole* widget tree.
Everything else is a self-contained widget that this file plugs together.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QColorDialog,
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSlider,
    QStatusBar,
    QStyle,
    QToolButton,
    QWidget,
    QWidgetAction,
)

from PIL import Image

from img2pxl.gui.controller import Controller
from img2pxl.gui.widgets.controls_panel import ControlsPanel
from img2pxl.gui.widgets.export_dialog import ExportDialog, ExportInputs
from img2pxl.gui.widgets.preview_pane import PreviewPane
from img2pxl.io.loader import load_image, load_image_sequence


def _make_grid_icon() -> QIcon:
    """Render a small grid into a 16×16 transparent pixmap for the toolbar.

    Qt's ``StandardPixmap`` enum has no real grid glyph, so we paint one
    ourselves. The icon gives ``grid_action`` something to render under
    the native toolbar style — important on macOS, where a text-only
    checkable toolbar button's "checked" highlight is too subtle to read
    against the surrounding chrome. An icon anchors that highlight so
    the on/off state is obvious at a glance.
    """
    pm = QPixmap(16, 16)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    # Light grey reads well on the dark toolbar Qt uses by default on
    # macOS; if the project ever supports a light theme, wire this to
    # ``palette().color(WindowText)`` instead.
    pen = QPen(QColor(220, 220, 220))
    pen.setWidth(1)
    painter.setPen(pen)
    # Outer rectangle + two internal verticals + two horizontals — a
    # 3×3 grid that reads unambiguously as "pixel grid" at 16×16.
    painter.drawRect(1, 1, 13, 13)
    painter.drawLine(6, 1, 6, 14)
    painter.drawLine(10, 1, 10, 14)
    painter.drawLine(1, 6, 14, 6)
    painter.drawLine(1, 10, 14, 10)
    painter.end()
    return QIcon(pm)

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

        # ---- Pixel-grid overlay state ------------------------------------
        # Per-session only — no QSettings persistence (project doesn't use
        # any). Defaults match the look in the original mockup: dark line
        # at ~31% alpha. The opacity slider clamps to >=10 so an "on"
        # toggle never silently means invisible.
        self._grid_color: QColor = QColor(0, 0, 0)
        self._grid_opacity: int = 80           # 0..255
        # Every slider widget we build for opacity (one per menu the
        # control appears in) is registered here so they can be kept in
        # lockstep when any one of them moves. See _on_grid_opacity_changed.
        self._opacity_sliders: list[QSlider] = []

        # ---- Menu bar + toolbar ------------------------------------------
        # Build the menus first so the QAction instances exist; the toolbar
        # then re-uses the same QActions so enabled state, shortcuts, and
        # triggers stay automatically synced between menu and toolbar.
        self._source_path: Path | None = None
        self._build_menu()
        self._build_view_menu()
        self._build_toolbar()

        # Push the initial grid style down to the preview pane so the
        # scene's cached state matches our own. Visibility stays False
        # (grid_action starts unchecked), so nothing draws until the
        # user toggles it.
        self.preview.set_grid_color(self._grid_color)
        self.preview.set_grid_opacity(self._grid_opacity)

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

    def _build_view_menu(self) -> None:
        # Three menu items share one canonical set of QActions:
        #   1. The View menu (built here).
        #   2. The toolbar tool-button face (built in _build_toolbar).
        #   3. The toolbar tool-button dropdown popup (also _build_toolbar).
        # Sharing the QAction means checked-state, tooltips, shortcut,
        # and enabled-state stay in sync across all three with no extra
        # wiring on our side.
        self.grid_action = QAction("&Pixel grid", self)
        self.grid_action.setCheckable(True)
        self.grid_action.setChecked(False)
        self.grid_action.setShortcut(QKeySequence("Ctrl+G"))
        self.grid_action.setToolTip("Toggle pixel grid overlay (Ctrl+G)")
        # The icon anchors the toolbar button's native checked-state
        # highlight — without it, the on/off state is essentially
        # invisible on macOS where text-only checkable QToolButtons
        # don't render a clear pressed appearance.
        self.grid_action.setIcon(_make_grid_icon())
        self.grid_action.toggled.connect(self.preview.set_grid_visible)

        # Color picker — opens QColorDialog and writes the RGB back. We
        # deliberately strip the dialog's alpha component so the opacity
        # slider stays the single source of truth for line transparency.
        self.grid_color_action = QAction("Grid &color…", self)
        self.grid_color_action.triggered.connect(self._on_pick_grid_color)

        view_menu = self.menuBar().addMenu("&View")
        view_menu.addAction(self.grid_action)
        view_menu.addAction(self.grid_color_action)
        # Opacity widget action lives inside the View menu and gets a
        # twin inside the toolbar popup — see _build_toolbar. We build a
        # fresh widget per menu because a QWidget can only have one
        # parent; cross-menu sync happens through _on_grid_opacity_changed.
        view_menu.addAction(self._build_opacity_widget_action(parent=view_menu))

    def _build_opacity_widget_action(self, parent: QObject) -> QWidgetAction:
        """Factory: a horizontal label + slider + value-label, in a QWidgetAction.

        Callable twice (View menu + toolbar popup) since QWidget parents
        are single-owner. Each call appends the new slider to
        ``self._opacity_sliders`` so the cross-menu sync slot can keep
        them in lockstep.
        """
        holder = QWidget(parent if isinstance(parent, QWidget) else None)
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addWidget(QLabel("Opacity"))

        slider = QSlider(Qt.Orientation.Horizontal, holder)
        # 10..255: keeping the floor above zero means the user can never
        # accidentally land on "on but invisible" by dragging fully left.
        slider.setRange(10, 255)
        slider.setValue(self._grid_opacity)
        slider.setFixedWidth(140)
        slider.valueChanged.connect(self._on_grid_opacity_changed)
        layout.addWidget(slider)

        value_lbl = QLabel(str(self._grid_opacity), holder)
        value_lbl.setMinimumWidth(28)
        # Lambda default-arg binds the *current* value_lbl reference so
        # this stays correct across multiple factory calls.
        slider.valueChanged.connect(lambda v, lbl=value_lbl: lbl.setText(str(v)))
        layout.addWidget(value_lbl)

        self._opacity_sliders.append(slider)

        wa = QWidgetAction(parent)
        wa.setDefaultWidget(holder)
        return wa

    def _on_grid_opacity_changed(self, value: int) -> None:
        # Push to the preview pane, then echo to every *other* registered
        # slider so the View menu and toolbar popup show the same value
        # no matter which one the user dragged. blockSignals avoids a
        # feedback loop where the echo re-fires this slot.
        self._grid_opacity = int(value)
        self.preview.set_grid_opacity(self._grid_opacity)
        for s in self._opacity_sliders:
            if s.value() != value:
                s.blockSignals(True)
                s.setValue(value)
                s.blockSignals(False)

    def _on_pick_grid_color(self) -> None:
        # Pass only the opaque RGB to the dialog; on accept, store back
        # without alpha so the slider remains the single source of truth.
        initial = QColor(self._grid_color)
        initial.setAlpha(255)
        chosen = QColorDialog.getColor(initial, self, "Grid color")
        if not chosen.isValid():
            return
        self._grid_color = QColor(chosen.red(), chosen.green(), chosen.blue())
        self.preview.set_grid_color(self._grid_color)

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

        # ----- Pixel-grid toggle -----
        # Use toolbar.addAction() — the same idiom as Open / Export
        # above — so Qt creates and styles the QToolButton internally.
        # That gets us the platform's native checked-state highlight
        # (essential on macOS) and a click that routes straight to the
        # action's toggle. An earlier version wrapped grid_action in a
        # custom QToolButton with MenuButtonPopup mode to pack the
        # settings popup into the same widget — on macOS the native
        # style merged the face and arrow regions, so the whole button
        # opened the popup and the toggle never fired. Splitting the
        # toggle from its settings is the durable cross-platform fix.
        toolbar.addAction(self.grid_action)

        # ----- Pixel-grid settings popup (separate button) -----
        # A dedicated dropdown with InstantPopup mode: every click
        # opens the colour / opacity menu, no ambiguity with the
        # toggle next to it. Keeping it as its own toolbar control
        # preserves the one-click access to colour + opacity that was
        # part of the original UX decision — it just lives in its own
        # button now instead of sharing one with the toggle.
        grid_settings_btn = QToolButton(toolbar)
        grid_settings_btn.setText("Grid…")
        grid_settings_btn.setToolTip("Grid color and opacity")
        grid_settings_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        grid_settings_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        popup = QMenu(grid_settings_btn)
        popup.addAction(self.grid_color_action)
        popup.addAction(self._build_opacity_widget_action(parent=popup))
        grid_settings_btn.setMenu(popup)
        toolbar.addWidget(grid_settings_btn)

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
        # Forward current grid state so the dialog can pre-tick its
        # "Include grid overlay" checkbox and bake the same color +
        # opacity into the upscaled-PNG / SVG outputs. We pass a plain
        # RGBA tuple (not QColor) so the IO layer can stay Qt-free.
        dlg = ExportDialog(
            ExportInputs(
                true_resolution=result.true_resolution,
                display=result.display,
                source_basename=self._source_path.stem,
                source_frames=source_frames,
                pipeline_snapshot=self.controller.pipeline.snapshot(),
                grid_enabled=self.grid_action.isChecked(),
                grid_color=(
                    self._grid_color.red(),
                    self._grid_color.green(),
                    self._grid_color.blue(),
                    self._grid_opacity,
                ),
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
        # Derive the integer upscale factor and push it to the grid
        # overlay so cell pitch tracks pipeline changes (e.g. the user
        # adjusting downscale.target_size). UpscaleStage guarantees
        # ``display = true_res × integer_scale``, so floor-division is
        # exact — the guard is purely defensive against future changes.
        true_w = result.true_resolution.size[0]
        cell = result.display.size[0] // true_w if true_w > 0 else 0
        self.preview.set_grid_cell_size(cell)

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 — Qt naming
        self.controller.shutdown()
        super().closeEvent(event)
