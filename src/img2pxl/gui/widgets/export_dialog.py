"""Export dialog — per-format checkboxes, filename pattern, output directory.

The dialog reads the format registry from :mod:`img2pxl.io.exporters` and
builds a row per format. The user picks an output directory, a filename
pattern (``{basename}_{format}_{size}``), and ticks every format they want
written. On accept, it calls each exporter's writer in turn.

Two routing modes:

* **Static formats** (``is_animated=False`` in the registry) run
  synchronously inside :meth:`accept`. Their writer signature is
  ``writer(image, path, **opts)``.
* **Animated formats** (``is_animated=True``) need the source frame
  sequence pushed through the pipeline with a frozen global palette to
  avoid temporal flicker. That can take seconds, so we hand off to a
  dedicated :class:`_AnimatedExportWorker` running on its own
  :class:`QThread` and surface a :class:`QProgressBar`. Their writer
  signature is ``writer(frames, path, **opts)`` — the dialog passes
  pipeline-processed frames, not the original sources.

The preview :class:`~img2pxl.gui.worker.Worker` is intentionally **not**
reused for export — its latest-job-wins semantics are correct for live
preview (drop stale slider drags) but wrong for export (every frame
matters).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image
from PySide6.QtCore import QObject, QThread, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from img2pxl.core.animation import derive_global_palette
from img2pxl.core.pipeline import Pipeline
from img2pxl.io.exporters import EXPORTERS

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dialog data contract
# ---------------------------------------------------------------------------


@dataclass
class ExportInputs:
    """Everything the dialog needs to be able to write every format.

    ``true_resolution`` / ``display`` cover the static path. The animated
    fields are optional — when ``source_frames`` is set, the animated rows
    light up; otherwise they're disabled and a hint explains why.
    """

    true_resolution: Image.Image
    display: Image.Image
    source_basename: str
    # Animated-export state. ``source_frames`` is the list of *original*
    # input frames; the dialog runs them through the pipeline on a worker
    # thread to produce pipeline-processed output frames. The snapshot
    # gives the worker thread the user's current settings without sharing
    # the live pipeline object (which the preview worker is still using).
    source_frames: list[Image.Image] | None = None
    pipeline_snapshot: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Pixel-grid overlay state, forwarded from MainWindow so the dialog
    # can default the "Include grid overlay" checkbox to whatever the
    # preview is showing right now and bake the *same* color + opacity
    # into display-resolution outputs. Plain RGBA tuple — not QColor —
    # so the IO writers stay Qt-free.
    grid_enabled: bool = False
    grid_color: tuple[int, int, int, int] = (0, 0, 0, 80)


# ---------------------------------------------------------------------------
# Animated export worker
# ---------------------------------------------------------------------------


class _AnimatedExportJob:
    """One animated-export job's parameters.

    Lives on the *main* thread; serialized into the worker on the cross-
    thread call. Holding it as a small dataclass-like keeps the
    Signal/Slot signature manageable.
    """

    __slots__ = ("fmt_id", "writer", "target", "options", "frame_ms", "sample_count")

    def __init__(
        self,
        fmt_id: str,
        writer: Callable,
        target: Path,
        options: dict[str, Any],
        frame_ms: int,
        sample_count: int,
    ) -> None:
        self.fmt_id = fmt_id
        self.writer = writer
        self.target = target
        self.options = options
        self.frame_ms = frame_ms
        self.sample_count = sample_count


class _AnimatedExportWorker(QObject):
    """Runs pipeline + animated writers in a background thread.

    Owns a *fresh* :class:`Pipeline` instance (built from the snapshot)
    so the preview worker on the main pipeline isn't disturbed. The
    pipeline-processed frames are derived once per call and reused for
    every selected animated format — avoids re-running the pipeline N×
    for N animated outputs.
    """

    progress = Signal(int, int, str)            # done, total, stage_label
    finished = Signal(list, list)               # (written_paths, errors)
    _dispatch = Signal(object, object, object)  # (source_frames, snapshot, jobs)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._thread = QThread(self)
        self._inner = _AnimatedExportInner()
        self._inner.moveToThread(self._thread)
        self._dispatch.connect(self._inner.run_jobs)
        self._inner.progress.connect(self.progress)
        self._inner.finished.connect(self.finished)
        self._thread.start()

    def submit(
        self,
        source_frames: list[Image.Image],
        snapshot: dict[str, dict[str, Any]],
        jobs: list[_AnimatedExportJob],
    ) -> None:
        self._dispatch.emit(source_frames, snapshot, jobs)

    def shutdown(self) -> None:
        self._thread.quit()
        self._thread.wait(5000)


class _AnimatedExportInner(QObject):
    """Lives on the worker thread; knows nothing about the dialog."""

    progress = Signal(int, int, str)
    finished = Signal(list, list)

    @Slot(object, object, object)
    def run_jobs(
        self,
        source_frames: list[Image.Image],
        snapshot: dict[str, dict[str, Any]],
        jobs: list[_AnimatedExportJob],
    ) -> None:
        written: list[str] = []
        errors: list[str] = []
        try:
            # One fresh pipeline per job batch — cheap (~ms) and avoids
            # racing the preview worker's pipeline on the main thread.
            pipeline = Pipeline()
            pipeline.apply_snapshot(snapshot)

            if not jobs:
                self.finished.emit(written, errors)
                return

            # Use the (max) requested sample_count across all selected
            # animated jobs so they share the same derived palette. This
            # matters when exporting both GIF and APNG: visually identical
            # palettes mean the two outputs look the same.
            sample_count = max(j.sample_count for j in jobs)
            num_colors = int(pipeline.quantize.params.get("num_colors", 16))

            self.progress.emit(0, len(source_frames), "Deriving palette")
            palette = derive_global_palette(
                source_frames, num_colors=num_colors, sample_count=sample_count
            )

            def _on_progress(done: int, total: int) -> None:
                self.progress.emit(done, total, "Processing frames")

            results = pipeline.run_sequence(
                source_frames, fixed_palette=palette, progress=_on_progress
            )
            processed_frames = [r.true_resolution for r in results]

            for j, job in enumerate(jobs, start=1):
                self.progress.emit(j - 1, len(jobs), f"Writing {job.fmt_id}")
                try:
                    job.writer(processed_frames, job.target, **job.options)
                    written.append(str(job.target))
                except Exception as exc:  # noqa: BLE001 — surface to the user
                    log.exception("Animated export failed for %s", job.fmt_id)
                    errors.append(f"{job.fmt_id}: {exc}")

            self.progress.emit(len(jobs), len(jobs), "Done")
        except Exception as exc:  # noqa: BLE001 — defensive top-level surface
            log.exception("Animated export batch crashed")
            errors.append(f"animated batch: {exc}")
        self.finished.emit(written, errors)


# ---------------------------------------------------------------------------
# Dialog
# ---------------------------------------------------------------------------


# Row state recorded as we build the UI. ``options_widgets`` keys are the
# option names (``frame_ms``, ``scale``, ``loop_forever``, …) and values
# are either QSpinBox (int) or QCheckBox (bool).
_RowState = tuple[QCheckBox, dict[str, QWidget], Callable, str, str, bool]


class ExportDialog(QDialog):
    """Modal "write the result in N formats" dialog."""

    def __init__(self, inputs: ExportInputs, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export")
        self._inputs = inputs
        self._animated_worker: _AnimatedExportWorker | None = None

        # Per-format state.
        self._rows: list[_RowState] = []

        outer = QVBoxLayout(self)

        # Output directory + filename pattern.
        self._dir_edit = QLineEdit(str(Path.home() / "Pictures" / "img2pxl"))
        browse_btn = QPushButton("Browse…")
        browse_btn.clicked.connect(self._on_browse)
        dir_row = QHBoxLayout()
        dir_row.addWidget(QLabel("Output directory"))
        dir_row.addWidget(self._dir_edit, 1)
        dir_row.addWidget(browse_btn)
        outer.addLayout(dir_row)

        self._pattern_edit = QLineEdit("{basename}_{format}")
        pattern_row = QHBoxLayout()
        pattern_row.addWidget(QLabel("Filename pattern"))
        pattern_row.addWidget(self._pattern_edit, 1)
        outer.addLayout(pattern_row)
        outer.addWidget(QLabel("Available placeholders: {basename}, {format}, {size}"))

        # Grid-overlay opt-in. We default to whatever the live preview's
        # toggle is set to (passed in via ExportInputs.grid_enabled) so
        # users who toggled the preview grid on don't have to find this
        # checkbox separately. The hint text spells out that only the
        # display-resolution formats honour it — true-resolution outputs
        # ignore the flag silently (their writers swallow it via **_).
        self._grid_cb = QCheckBox(
            "Include grid overlay (applies to upscaled PNG and SVG)"
        )
        self._grid_cb.setChecked(inputs.grid_enabled)
        outer.addWidget(self._grid_cb)

        # Format rows.
        outer.addWidget(QLabel("Formats:"))
        for entry in EXPORTERS:
            fmt_id, label, ext, writer, options_schema, is_animated = _unpack_registry(entry)
            row_widget = self._build_row(
                fmt_id, label, ext, writer, options_schema, is_animated
            )
            outer.addWidget(row_widget)

        outer.addStretch(1)

        # Progress bar (hidden until an animated export is in flight).
        self._progress_label = QLabel("")
        self._progress_label.setVisible(False)
        self._progress_bar = QProgressBar()
        self._progress_bar.setVisible(False)
        outer.addWidget(self._progress_label)
        outer.addWidget(self._progress_bar)

        # Standard OK / Cancel.
        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        outer.addWidget(self._buttons)

    # ------------------------------------------------------------------
    # Row construction
    # ------------------------------------------------------------------

    def _build_row(
        self,
        fmt_id: str,
        label: str,
        ext: str,
        writer: Callable,
        options_schema: list[tuple],
        is_animated: bool,
    ) -> QWidget:
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)

        cb = QCheckBox(label)
        # Default-check the two most useful formats; the rest are opt-in.
        if fmt_id in ("png_true", "png_upscale"):
            cb.setChecked(True)
        # Animated rows are disabled when the user opened a still image —
        # the dialog has no frame sequence to feed them.
        if is_animated and not self._inputs.source_frames:
            cb.setEnabled(False)
            cb.setToolTip("Open an animated input to enable this format.")
        h.addWidget(cb, 1)

        opts_widgets: dict[str, QWidget] = {}
        for spec in options_schema:
            key, type_, default, opt_label, extra = _unpack_option_spec(spec)
            if type_ is int:
                sb = QSpinBox()
                lo, hi = extra if extra is not None else (1, 64)
                sb.setRange(int(lo), int(hi))
                sb.setValue(int(default))
                sb.setPrefix(f"{opt_label}: " if opt_label else "")
                h.addWidget(sb)
                opts_widgets[key] = sb
            elif type_ is bool:
                bcb = QCheckBox(opt_label or key)
                bcb.setChecked(bool(default))
                h.addWidget(bcb)
                opts_widgets[key] = bcb
            else:  # pragma: no cover — internal invariant on registry
                raise TypeError(f"Unsupported option type for {fmt_id}.{key}: {type_!r}")

        self._rows.append((cb, opts_widgets, writer, ext, fmt_id, is_animated))
        return row

    # ------------------------------------------------------------------
    # Browse / accept
    # ------------------------------------------------------------------

    def _on_browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Output directory", self._dir_edit.text())
        if chosen:
            self._dir_edit.setText(chosen)

    def accept(self) -> None:  # type: ignore[override]
        out_dir = Path(self._dir_edit.text()).expanduser()
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "Could not create output directory", str(exc))
            return

        pattern = self._pattern_edit.text() or "{basename}_{format}"
        size_tag = f"{self._inputs.true_resolution.size[0]}x{self._inputs.true_resolution.size[1]}"
        written: list[str] = []
        errors: list[str] = []

        # ----- Static formats run inline -----
        image = self._inputs.true_resolution
        animated_jobs: list[_AnimatedExportJob] = []

        for cb, opts, writer, ext, fmt_id, is_animated in self._rows:
            if not cb.isChecked():
                continue
            options = _gather_option_values(opts)
            # Thread the grid-overlay opt-in through every static writer.
            # Only ``png.write_upscaled`` and ``svg.write`` look at these
            # kwargs; the rest swallow them via ``**_`` and produce
            # grid-free output as before. We use setdefault so a future
            # per-format option named "grid" or "grid_color" still wins.
            options.setdefault("grid", self._grid_cb.isChecked())
            options.setdefault("grid_color", self._inputs.grid_color)
            target = out_dir / (pattern.format(
                basename=self._inputs.source_basename,
                format=fmt_id,
                size=size_tag,
            ) + ext)

            if is_animated:
                # Each animated job carries the values needed both by the
                # writer and by the pipeline pre-pass (sample_count drives
                # palette derivation upstream of the writer).
                animated_jobs.append(_AnimatedExportJob(
                    fmt_id=fmt_id,
                    writer=writer,
                    target=target,
                    options=options,
                    frame_ms=int(options.get("frame_ms", 100)),
                    sample_count=int(options.get("sample_count", 8)),
                ))
                continue

            try:
                writer(image, target, **options)
                written.append(str(target))
            except Exception as exc:  # noqa: BLE001 — surface to the user
                errors.append(f"{fmt_id}: {exc}")

        if not animated_jobs:
            self._report(written, errors)
            super().accept()
            return

        # ----- Animated formats run on a worker thread -----
        if not self._inputs.source_frames:
            # Defensive — the checkboxes should be disabled in this case.
            self._report(
                written, errors + ["animated: no source frames available"]
            )
            super().accept()
            return

        self._begin_animated_export(animated_jobs, written, errors)

    # ------------------------------------------------------------------
    # Animated-export plumbing
    # ------------------------------------------------------------------

    def _begin_animated_export(
        self,
        jobs: list[_AnimatedExportJob],
        written_so_far: list[str],
        errors_so_far: list[str],
    ) -> None:
        # Lock the UI: disable everything in the button box except cancel,
        # and surface the progress bar.
        ok_btn = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setEnabled(False)
        self._progress_label.setVisible(True)
        self._progress_bar.setVisible(True)
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_label.setText("Preparing animated export…")

        self._animated_worker = _AnimatedExportWorker(self)
        self._animated_worker.progress.connect(self._on_animated_progress)
        self._animated_worker.finished.connect(
            lambda w, e: self._on_animated_finished(
                w, e, written_so_far, errors_so_far
            )
        )
        self._animated_worker.submit(
            list(self._inputs.source_frames or []),
            self._inputs.pipeline_snapshot,
            jobs,
        )

    @Slot(int, int, str)
    def _on_animated_progress(self, done: int, total: int, label: str) -> None:
        total = max(total, 1)
        self._progress_bar.setRange(0, total)
        self._progress_bar.setValue(done)
        self._progress_label.setText(f"{label} ({done}/{total})")

    @Slot(list, list)
    def _on_animated_finished(
        self,
        worker_written: list[str],
        worker_errors: list[str],
        prior_written: list[str],
        prior_errors: list[str],
    ) -> None:
        if self._animated_worker is not None:
            self._animated_worker.shutdown()
            self._animated_worker = None
        self._report(
            prior_written + worker_written,
            prior_errors + worker_errors,
        )
        super().accept()

    # ------------------------------------------------------------------
    # Result reporting
    # ------------------------------------------------------------------

    def _report(self, written: list[str], errors: list[str]) -> None:
        if errors:
            QMessageBox.warning(
                self,
                "Some exports failed",
                "\n".join(errors)
                + ("\n\nWritten:\n" + "\n".join(written) if written else ""),
            )
        else:
            QMessageBox.information(
                self,
                "Export complete",
                "Wrote:\n" + "\n".join(written) if written else "Nothing selected.",
            )


# ---------------------------------------------------------------------------
# Registry / options-schema helpers
# ---------------------------------------------------------------------------


def _unpack_registry(entry: tuple) -> tuple[str, str, str, Callable, list[tuple], bool]:
    """Accept both 5-tuple and 6-tuple registry entries.

    The 5-tuple form (legacy) implies ``is_animated=False``. The 6-tuple
    form was introduced when animated exporters landed and is the
    canonical shape going forward.
    """
    if len(entry) == 6:
        fmt_id, label, ext, writer, schema, is_animated = entry
        return fmt_id, label, ext, writer, schema, bool(is_animated)
    if len(entry) == 5:
        fmt_id, label, ext, writer, schema = entry
        return fmt_id, label, ext, writer, schema, False
    raise ValueError(
        f"Bad EXPORTERS entry length: expected 5 or 6 elements, got {len(entry)}"
    )


def _unpack_option_spec(spec: tuple) -> tuple[str, type, Any, str, tuple | None]:
    """Accept both 4-tuple and 5-tuple option specs.

    4-tuple ``(key, type, default, label)`` is the legacy shape; missing
    ``extra`` defaults to ``(1, 64)`` for ints and ``None`` for bools.
    """
    if len(spec) == 5:
        return spec  # type: ignore[return-value]
    if len(spec) == 4:
        key, type_, default, label = spec
        extra = (1, 64) if type_ is int else None
        return key, type_, default, label, extra
    raise ValueError(
        f"Bad option spec length: expected 4 or 5 elements, got {len(spec)}"
    )


def _gather_option_values(opts_widgets: dict[str, QWidget]) -> dict[str, Any]:
    """Extract current values from the per-row option widgets.

    Heterogeneous widgets share one dict — :class:`QSpinBox` exposes
    ``.value()``, :class:`QCheckBox` exposes ``.isChecked()``.
    """
    out: dict[str, Any] = {}
    for key, widget in opts_widgets.items():
        if isinstance(widget, QSpinBox):
            out[key] = widget.value()
        elif isinstance(widget, QCheckBox):
            out[key] = widget.isChecked()
        else:  # pragma: no cover — invariant
            raise TypeError(f"Unsupported option widget for {key}: {type(widget)!r}")
    return out


# Re-exports for callers that previously imported numpy via this module
# (kept lazy to avoid circular imports during test collection).
_ = np  # silence "unused import" linters; numpy is used transitively
