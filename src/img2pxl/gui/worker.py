"""Background worker that runs the pipeline off the UI thread.

The pattern:

* Main thread changes a slider → ``Controller`` schedules a debounce timer.
* When the timer fires, ``Controller`` calls ``Worker.submit(image, snapshot)``.
* If the worker is idle, it starts running immediately. If it's already
  running, the new ``(image, snapshot)`` overwrites a single "pending" slot —
  any older pending job is discarded because the user only cares about the
  result of their most recent gesture.
* When a run completes, ``Worker`` emits ``resultReady(PipelineResult)``
  back to the main thread via Qt's queued-connection mechanism. The main
  thread updates the preview pixmap on its next event loop tick.

That overwrite-pending-job behavior is what makes dragging a slider stay
smooth even when the pipeline takes 200 ms per run.
"""

from __future__ import annotations

import logging
from typing import Any

from PIL import Image
from PySide6.QtCore import QObject, QThread, Signal, Slot

from img2pxl.core.pipeline import Pipeline, PipelineResult

log = logging.getLogger(__name__)


class _WorkerObject(QObject):
    """Lives in the worker thread. Knows nothing about the GUI."""

    resultReady = Signal(object)  # emits PipelineResult
    failed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._pipeline = Pipeline()

    @Slot(object, object)
    def run_once(self, image: Image.Image, snapshot: dict[str, dict[str, Any]]) -> None:
        try:
            self._pipeline.apply_snapshot(snapshot)
            result = self._pipeline.run(image)
        except Exception as exc:  # noqa: BLE001 — we propagate the message to the UI
            log.exception("Pipeline run failed")
            self.failed.emit(str(exc))
            return
        self.resultReady.emit(result)


class Worker(QObject):
    """Owns the worker thread and the latest-job-wins dispatch.

    Note that ``Worker`` itself lives in the main thread; it owns the
    ``QThread`` that actually executes the pipeline, and uses a queued
    signal to hop the call across the thread boundary.
    """

    resultReady = Signal(object)  # PipelineResult
    failed = Signal(str)
    _dispatch = Signal(object, object)  # private: (image, snapshot)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._thread = QThread(self)
        self._worker = _WorkerObject()
        self._worker.moveToThread(self._thread)

        # Forward worker signals as our own public signals (still queued
        # because the worker lives in another thread).
        self._worker.resultReady.connect(self._on_result_ready)
        self._worker.failed.connect(self.failed)

        # Cross-thread call: dispatching from main thread, executed by the
        # worker thread. PySide6 picks the queued-connection automatically.
        self._dispatch.connect(self._worker.run_once)

        self._thread.start()

        # Latest-wins dispatch state.
        self._busy = False
        self._pending: tuple[Image.Image, dict[str, dict[str, Any]]] | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def submit(self, image: Image.Image, snapshot: dict[str, dict[str, Any]]) -> None:
        """Request a new pipeline run; drops any earlier pending request."""
        if not self._busy:
            self._busy = True
            self._dispatch.emit(image, snapshot)
        else:
            # Overwrite, don't queue. Only the most recent submission matters.
            self._pending = (image, snapshot)

    def shutdown(self) -> None:
        """Stop the worker thread cleanly. Call from MainWindow.closeEvent."""
        self._thread.quit()
        self._thread.wait(2000)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @Slot(object)
    def _on_result_ready(self, result: PipelineResult) -> None:
        self.resultReady.emit(result)
        if self._pending is not None:
            image, snapshot = self._pending
            self._pending = None
            # Still busy from the caller's perspective; we're just chaining
            # the next job immediately.
            self._dispatch.emit(image, snapshot)
        else:
            self._busy = False
