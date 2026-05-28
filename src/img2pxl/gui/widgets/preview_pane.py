"""Side-by-side preview pane with synchronized pan/zoom and optional timeline.

Two ``QGraphicsView``s, each backed by its own ``QGraphicsScene`` holding a
single ``QGraphicsPixmapItem``. The two views share a transform so panning
or zooming either one moves both — important for visually comparing what
the pipeline did to a specific region of the original.

For animated inputs the pane gains a thin timeline row beneath the views:
play/pause button, frame slider, and a ``frame n / N`` label. The pane
itself stays presentation-only: it emits :attr:`frame_changed` and lets
the controller decide which frame to render. The play timer also lives
here — keeping the controller free of UI timing constants.

We intentionally keep this dumb: it knows how to display a pair of images,
zoom them together, and ask the world to seek. It does not know what the
pipeline is or which buttons are pressed elsewhere; those concerns live
in the controller.
"""

from __future__ import annotations

import numpy as np
from PIL import Image
from PySide6.QtCore import QLineF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)


def pil_to_qimage(img: Image.Image) -> QImage:
    """Convert a Pillow image to a QImage without using deprecated APIs.

    We go through raw bytes and an explicit format constant so this works
    across Pillow versions. RGBA is the only mode we accept because the
    pipeline normalizes everything to RGB or RGBA anyway, and adding alpha
    to an RGB image is cheap (one ``convert``).
    """
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8)
    h, w, _ = arr.shape
    # The bytesPerLine argument is critical: it must be w * 4 for RGBA,
    # otherwise Qt mis-strides the buffer and the image renders garbled.
    qimg = QImage(arr.tobytes(), w, h, w * 4, QImage.Format.Format_RGBA8888)
    # The numpy array goes out of scope after this function returns. .copy()
    # forces Qt to take ownership of the pixel buffer.
    return qimg.copy()


class _ZoomableView(QGraphicsView):
    """A QGraphicsView with Ctrl+wheel zoom and middle-mouse pan."""

    # Per-step zoom factor when scrolling the wheel. 1.15 is a nice
    # perceptual speed — fast enough to be useful, slow enough to be
    # controllable.
    _ZOOM_STEP = 1.15

    def __init__(self, peer_callback=None) -> None:
        super().__init__()
        self._peer_callback = peer_callback
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        # Hard-edged pixel art deserves nearest-neighbor scaling. Smoothing
        # would defeat the point.
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # A subtle dark background makes both transparent edges and bright
        # palettes visible.
        self.setBackgroundBrush(self.palette().window())

    def wheelEvent(self, event: QWheelEvent) -> None:
        # Hold Ctrl (or Cmd on macOS — Qt unifies these as ControlModifier)
        # to zoom; otherwise pan vertically as usual.
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = self._ZOOM_STEP if event.angleDelta().y() > 0 else 1 / self._ZOOM_STEP
            self.scale(factor, factor)
            if self._peer_callback is not None:
                self._peer_callback(factor)
        else:
            super().wheelEvent(event)


# Default playback interval for the timeline ▶ button. Matches the
# default frame duration of the animated exporters so "play in preview"
# and "exported file" feel the same.
_DEFAULT_PLAY_INTERVAL_MS = 100


class _GridScene(QGraphicsScene):
    """A QGraphicsScene that paints a hairline pixel grid on top of its items.

    The grid aligns to every Nth scene unit, where N is the integer
    upscale factor pushed in by MainWindow (``display_w // true_w``).
    Drawing happens in ``drawForeground`` so the lines land *after* the
    pixmap item — including across any transparent regions — without
    juggling z-values or extra ``QGraphicsItem`` instances.

    Each setter calls ``self.invalidate(layers=ForegroundLayer)`` so the
    cached pixmap layer never repaints when only the grid state changes.
    That makes opacity-slider drags feel instant even at large display
    sizes.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # Default to a dark line at ~31% alpha — matches the screenshot
        # the feature was modelled on. MainWindow pushes its own values
        # right after construction; these are just safe fallbacks.
        self._visible: bool = False
        self._color: QColor = QColor(0, 0, 0)
        self._alpha: int = 80
        self._cell_size: int = 0

    # ------------------------------------------------------------------
    # Public setters — all repaint only the foreground layer.
    # ------------------------------------------------------------------

    def set_grid_visible(self, visible: bool) -> None:
        self._visible = bool(visible)
        self.invalidate(layers=QGraphicsScene.SceneLayer.ForegroundLayer)

    def set_grid_color(self, color: QColor) -> None:
        # Store RGB only; alpha is held separately so the opacity slider
        # remains the single source of truth for line transparency.
        self._color = QColor(color.red(), color.green(), color.blue())
        self.invalidate(layers=QGraphicsScene.SceneLayer.ForegroundLayer)

    def set_grid_opacity(self, alpha: int) -> None:
        # Clamp defensively — the GUI sliders use 10..255 but a future
        # caller might pass through anything.
        self._alpha = max(0, min(255, int(alpha)))
        self.invalidate(layers=QGraphicsScene.SceneLayer.ForegroundLayer)

    def set_grid_cell_size(self, cell: int) -> None:
        self._cell_size = max(0, int(cell))
        self.invalidate(layers=QGraphicsScene.SceneLayer.ForegroundLayer)

    # ------------------------------------------------------------------
    # Paint
    # ------------------------------------------------------------------

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:  # noqa: N802 — Qt naming
        # Three short-circuits, cheapest first:
        #   1. toggle off
        #   2. no integer upscale (cell < 2 would carpet the image with lines)
        #   3. no pixmap loaded yet (scene rect empty)
        if not self._visible or self._cell_size < 2:
            return
        scene_rect = self.sceneRect()
        if scene_rect.isEmpty():
            return

        # Compose RGB + stored alpha into a single QColor for the pen.
        # Building the QColor each paint is essentially free; storing it
        # cached would only matter if we paint millions of times a second.
        pen_color = QColor(self._color)
        pen_color.setAlpha(self._alpha)
        pen = QPen(pen_color)
        # width=0 + cosmetic=True is Qt's documented sentinel for
        # "always 1 device pixel" — lines stay hairline at any zoom and
        # never blur. Without cosmetic, lines would scale with the view
        # transform and look chunky when zoomed in.
        pen.setWidth(0)
        pen.setCosmetic(True)
        painter.setPen(pen)

        # Clip iteration to the exposed rect intersected with the scene
        # rect. Qt passes us ``rect`` (the dirty viewport area in scene
        # coordinates) so we only emit lines that can actually be seen.
        # Without this clamp, a zoomed-out 4096px display image would
        # iterate thousands of off-screen lines on every paint.
        visible = rect.intersected(scene_rect)
        cell = self._cell_size

        # First grid line at or above ``visible.left()`` whose x is a
        # multiple of cell. Walk by ``cell`` until past the right edge.
        first_x = int((visible.left() // cell) * cell)
        first_y = int((visible.top() // cell) * cell)
        # Lines extend the full sceneRect span (not the visible rect)
        # because Qt clips them at the viewport edge for us; this also
        # avoids visible "line ends" at the dirty-region boundary when
        # only part of the view is being redrawn.
        top = scene_rect.top()
        bottom = scene_rect.bottom()
        left = scene_rect.left()
        right = scene_rect.right()

        lines: list[QLineF] = []
        x = float(first_x)
        while x <= visible.right():
            lines.append(QLineF(x, top, x, bottom))
            x += cell
        y = float(first_y)
        while y <= visible.bottom():
            lines.append(QLineF(left, y, right, y))
            y += cell

        if lines:
            painter.drawLines(lines)


class PreviewPane(QWidget):
    """Two scenes, two views, synchronized transforms, optional timeline."""

    # Emitted by the timeline slider — index relative to the loaded
    # sequence. The controller listens to this and seeks the live preview.
    frame_changed = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._left_scene = QGraphicsScene(self)
        # The right (preview) scene is a _GridScene so it can paint an
        # optional pixel-grid overlay on top of the pixmap. The left
        # scene stays plain — the original image has no pixel-art grid
        # to align to. See _GridScene above for the rendering details.
        self._right_scene = _GridScene(self)
        self._left_item: QGraphicsPixmapItem | None = None
        self._right_item: QGraphicsPixmapItem | None = None

        # Each view tells the other to apply the same zoom factor via these
        # tiny lambdas. We only sync the zoom factor (not the scroll
        # position) because the two images can differ in size; trying to
        # keep scroll bars in lockstep is more confusing than helpful.
        self._left_view = _ZoomableView(peer_callback=lambda f: self._right_view.scale(f, f))
        self._right_view = _ZoomableView(peer_callback=lambda f: self._left_view.scale(f, f))
        self._left_view.setScene(self._left_scene)
        self._right_view.setScene(self._right_scene)

        # Outer vertical: views row on top, timeline row underneath. The
        # timeline row stays hidden until ``set_timeline(>0)``.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        views_row = QHBoxLayout()
        left_col = QVBoxLayout()
        left_col.addWidget(QLabel("Original"))
        left_col.addWidget(self._left_view)
        right_col = QVBoxLayout()
        right_col.addWidget(QLabel("Preview"))
        right_col.addWidget(self._right_view)
        views_row.addLayout(left_col, 1)
        views_row.addLayout(right_col, 1)
        outer.addLayout(views_row, 1)

        # ----- Timeline strip (hidden by default) -----
        self._timeline_row = QWidget()
        timeline_layout = QHBoxLayout(self._timeline_row)
        timeline_layout.setContentsMargins(4, 0, 4, 0)

        self._play_btn = QPushButton("▶")
        self._play_btn.setCheckable(True)
        self._play_btn.setFixedWidth(36)
        self._play_btn.toggled.connect(self._on_play_toggled)
        timeline_layout.addWidget(self._play_btn)

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setMinimum(0)
        self._slider.setMaximum(0)
        self._slider.valueChanged.connect(self._on_slider_changed)
        timeline_layout.addWidget(self._slider, 1)

        self._frame_label = QLabel("frame 0 / 0")
        self._frame_label.setMinimumWidth(80)
        self._frame_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        timeline_layout.addWidget(self._frame_label)
        outer.addWidget(self._timeline_row)
        self._timeline_row.setVisible(False)

        # Playback timer — local to the preview pane (presentation concern).
        self._play_timer = QTimer(self)
        self._play_timer.setInterval(_DEFAULT_PLAY_INTERVAL_MS)
        self._play_timer.timeout.connect(self._advance_frame)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_original(self, image: Image.Image | None) -> None:
        self._left_item = self._set_scene_image(self._left_scene, self._left_item, image)
        if image is not None:
            self._left_view.fitInView(self._left_item, Qt.AspectRatioMode.KeepAspectRatio)

    def set_preview(self, image: Image.Image | None) -> None:
        self._right_item = self._set_scene_image(self._right_scene, self._right_item, image)
        if image is not None and self._right_item is not None:
            self._right_view.fitInView(self._right_item, Qt.AspectRatioMode.KeepAspectRatio)

    # ----- Grid overlay --------------------------------------------------
    # Thin passthroughs to ``_right_scene``. They exist so callers (and
    # tests) never need to know that the right scene is a special
    # subclass — ``_GridScene`` stays an implementation detail.

    def set_grid_visible(self, visible: bool) -> None:
        self._right_scene.set_grid_visible(visible)

    def set_grid_color(self, color: QColor) -> None:
        self._right_scene.set_grid_color(color)

    def set_grid_opacity(self, alpha: int) -> None:
        """``alpha`` is in 0..255 (Qt's native scale)."""
        self._right_scene.set_grid_opacity(alpha)

    def set_grid_cell_size(self, cell: int) -> None:
        """Pitch in scene-units; equals the integer pipeline upscale factor."""
        self._right_scene.set_grid_cell_size(cell)

    def set_timeline(self, frame_count: int) -> None:
        """Show/hide the timeline strip.

        ``frame_count == 0`` hides the timeline (single-image mode);
        anything ``>= 2`` shows it with the slider range set to
        ``[0, frame_count - 1]``. A count of 1 also hides — a single-
        frame "sequence" doesn't need a timeline.
        """
        if frame_count < 2:
            self._stop_playback()
            self._timeline_row.setVisible(False)
            return
        # blockSignals so we don't fire frame_changed while wiring up.
        self._slider.blockSignals(True)
        self._slider.setMinimum(0)
        self._slider.setMaximum(frame_count - 1)
        self._slider.setValue(0)
        self._slider.blockSignals(False)
        self._frame_label.setText(f"frame 1 / {frame_count}")
        self._timeline_row.setVisible(True)

    def set_current_frame(self, idx: int) -> None:
        """Programmatic seek. Does not re-emit ``frame_changed``."""
        if idx == self._slider.value():
            return
        # Block signals so external setters don't loop back through us.
        self._slider.blockSignals(True)
        self._slider.setValue(idx)
        self._slider.blockSignals(False)
        self._update_frame_label()

    def set_playback_interval_ms(self, ms: int) -> None:
        """Adjust how fast ``▶`` advances frames. Reasonable range 16..2000."""
        self._play_timer.setInterval(max(16, int(ms)))

    # ------------------------------------------------------------------
    # Timeline internals
    # ------------------------------------------------------------------

    def _on_slider_changed(self, value: int) -> None:
        self._update_frame_label()
        self.frame_changed.emit(value)

    def _update_frame_label(self) -> None:
        total = self._slider.maximum() + 1
        current = self._slider.value() + 1 if total > 0 else 0
        self._frame_label.setText(f"frame {current} / {total}")

    def _on_play_toggled(self, playing: bool) -> None:
        if playing:
            self._play_btn.setText("⏸")
            self._play_timer.start()
        else:
            self._play_btn.setText("▶")
            self._play_timer.stop()

    def _stop_playback(self) -> None:
        # Used when the timeline is hidden — reset the toggle button so
        # the next time the timeline shows we're back in "▶" state.
        if self._play_btn.isChecked():
            self._play_btn.setChecked(False)

    def _advance_frame(self) -> None:
        if self._slider.maximum() == 0:
            return
        current = self._slider.value()
        next_idx = current + 1 if current < self._slider.maximum() else 0
        self._slider.setValue(next_idx)  # emits valueChanged → frame_changed

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @staticmethod
    def _set_scene_image(
        scene: QGraphicsScene,
        item: QGraphicsPixmapItem | None,
        image: Image.Image | None,
    ) -> QGraphicsPixmapItem | None:
        if image is None:
            if item is not None:
                scene.removeItem(item)
            return None
        pix = QPixmap.fromImage(pil_to_qimage(image))
        if item is None:
            item = scene.addPixmap(pix)
        else:
            item.setPixmap(pix)
        scene.setSceneRect(pix.rect().toRectF())
        return item
