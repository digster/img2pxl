"""Export dialog — per-format checkboxes, filename pattern, output directory.

The dialog reads the format registry from ``img2pxl.io.exporters`` and
builds a row per format. The user picks an output directory, a filename
pattern (``{basename}_{format}_{size}``), and ticks every format they want
written. On accept, it calls each exporter's ``write(...)`` in turn.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from img2pxl.io.exporters import EXPORTERS


@dataclass
class ExportInputs:
    """The two images the dialog needs to be able to write every format."""
    true_resolution: Image.Image
    display: Image.Image
    source_basename: str  # used in the filename pattern


class ExportDialog(QDialog):
    """Modal "write the result in N formats" dialog."""

    def __init__(self, inputs: ExportInputs, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export")
        self._inputs = inputs

        # Per-format state: (checkbox, options_widgets_dict, writer, default_ext)
        self._rows: list[tuple[QCheckBox, dict[str, QSpinBox], Callable, str, str]] = []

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
        outer.addWidget(QLabel(
            "Available placeholders: {basename}, {format}, {size}"
        ))

        # Format rows.
        outer.addWidget(QLabel("Formats:"))
        for fmt_id, label, ext, writer, options_schema in EXPORTERS:
            row_widget = self._build_row(fmt_id, label, ext, writer, options_schema)
            outer.addWidget(row_widget)

        outer.addStretch(1)

        # Standard OK / Cancel.
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    # ------------------------------------------------------------------
    # Row construction
    # ------------------------------------------------------------------

    def _build_row(
        self,
        fmt_id: str,
        label: str,
        ext: str,
        writer: Callable,
        options_schema: list[tuple[str, type, Any, str]],
    ) -> QWidget:
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)

        cb = QCheckBox(label)
        # Default-check the two most useful formats; the rest are opt-in.
        if fmt_id in ("png_true", "png_upscale"):
            cb.setChecked(True)
        h.addWidget(cb, 1)

        opts_widgets: dict[str, QSpinBox] = {}
        for key, type_, default, opt_label in options_schema:
            if type_ is int:
                sb = QSpinBox()
                sb.setRange(1, 64)
                sb.setValue(int(default))
                sb.setPrefix(f"{opt_label}: " if opt_label else "")
                h.addWidget(sb)
                opts_widgets[key] = sb

        self._rows.append((cb, opts_widgets, writer, ext, fmt_id))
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

        # Every exporter takes the true-resolution (small) image and applies
        # its own scaling rules. The pipeline's display-sized image exists
        # only for the on-screen preview; reusing it here would double-
        # scale anything that has its own size parameter (PNG upscale, SVG).
        image = self._inputs.true_resolution

        for cb, opts, writer, ext, fmt_id in self._rows:
            if not cb.isChecked():
                continue
            options = {key: w.value() for key, w in opts.items()}
            filename = pattern.format(
                basename=self._inputs.source_basename,
                format=fmt_id,
                size=size_tag,
            ) + ext
            target = out_dir / filename
            try:
                writer(image, target, **options)
                written.append(str(target))
            except Exception as exc:  # noqa: BLE001 — surface to the user
                errors.append(f"{fmt_id}: {exc}")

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
        super().accept()
