"""Side-by-side preview pane with synchronized pan/zoom.

Two ``QGraphicsView``s, each backed by its own ``QGraphicsScene`` holding a
single ``QGraphicsPixmapItem``. The two views share a transform so panning
or zooming either one moves both — important for visually comparing what
the pipeline did to a specific region of the original.

We intentionally keep this dumb: it knows how to display a pair of images
and zoom them together. It does not know what the pipeline is or which
buttons are pressed elsewhere; those concerns live in the controller.
"""

from __future__ import annotations

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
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


class PreviewPane(QWidget):
    """Two scenes, two views, synchronized transforms."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._left_scene = QGraphicsScene(self)
        self._right_scene = QGraphicsScene(self)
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

        # Layout: vertical labels above each view, the two views in a
        # horizontal splitter-style row below.
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        left_col = QVBoxLayout()
        left_col.addWidget(QLabel("Original"))
        left_col.addWidget(self._left_view)
        right_col = QVBoxLayout()
        right_col.addWidget(QLabel("Preview"))
        right_col.addWidget(self._right_view)

        layout.addLayout(left_col, 1)
        layout.addLayout(right_col, 1)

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
