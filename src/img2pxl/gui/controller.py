"""Controller — bridges widget state to the pipeline.

The controller owns:

* The source image (the most recently loaded one).
* The :class:`Pipeline` instance (shared by the worker for snapshotting).
* A debounce :class:`QTimer` that coalesces rapid parameter changes.
* The :class:`Worker` background thread that actually runs the pipeline.

It exposes a few methods the main window calls (``load_image``,
``request_run``, ``current_result``) and a couple of signals the main
window listens to (``result_ready``, ``status_message``).
"""

from __future__ import annotations

import logging
from typing import Any

from PIL import Image
from PySide6.QtCore import QObject, QTimer, Signal, Slot

from img2pxl.core.pipeline import Pipeline, PipelineResult
from img2pxl.gui.worker import Worker

log = logging.getLogger(__name__)

# 100 ms is fast enough to feel "live" while still coalescing the dozen
# valueChanged events that fire while dragging a slider.
_DEBOUNCE_MS = 100


class Controller(QObject):
    result_ready = Signal(object)        # PipelineResult
    status_message = Signal(str, int)    # message, timeout_ms (0 = persistent)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pipeline = Pipeline()
        self._worker = Worker(self)
        self._worker.resultReady.connect(self._on_worker_result)
        self._worker.failed.connect(self._on_worker_failed)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(_DEBOUNCE_MS)
        self._debounce.timeout.connect(self._dispatch_now)

        self._image: Image.Image | None = None
        self._last_result: PipelineResult | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def load_image(self, image: Image.Image) -> None:
        self._image = image
        # Loading a new image is a parameter change too — request a re-run.
        self.request_run(immediate=True)

    def current_image(self) -> Image.Image | None:
        return self._image

    def current_result(self) -> PipelineResult | None:
        return self._last_result

    def request_run(self, *, immediate: bool = False) -> None:
        """Schedule a pipeline run. The debounce timer collapses rapid calls."""
        if self._image is None:
            return
        if immediate:
            self._debounce.stop()
            self._dispatch_now()
        else:
            self._debounce.start()

    def shutdown(self) -> None:
        self._worker.shutdown()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _dispatch_now(self) -> None:
        if self._image is None:
            return
        snap = self.pipeline.snapshot()
        self._worker.submit(self._image, snap)
        self.status_message.emit("Running pipeline…", 0)

    @Slot(object)
    def _on_worker_result(self, result: PipelineResult) -> None:
        self._last_result = result
        self.result_ready.emit(result)
        self.status_message.emit(
            f"OK · {result.true_resolution.size[0]}×{result.true_resolution.size[1]}"
            f" · {result.color_count} colors · {result.elapsed_ms:.0f} ms",
            0,
        )

    @Slot(str)
    def _on_worker_failed(self, message: str) -> None:
        log.error("Pipeline failed: %s", message)
        self.status_message.emit(f"Pipeline error: {message}", 0)
