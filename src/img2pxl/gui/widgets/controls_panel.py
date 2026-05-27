"""Controls panel — one collapsible group per pipeline stage.

Each stage gets a ``QGroupBox`` with:

* A checkbox in the group title (Qt calls these "checkable group boxes") —
  toggling it flips ``stage.enabled``.
* The stage's specific sliders / spinboxes / combo boxes inside.

Whenever any widget changes, we emit ``params_changed`` with no payload;
the controller pulls the current settings off the pipeline directly via
``pipeline.snapshot()``. That indirection keeps this widget dumb — it
doesn't need to know what other stages exist or how the pipeline is wired.

There is one piece of unavoidable per-stage knowledge: which params each
stage exposes and what the sensible slider ranges are. We keep that in a
single ``_STAGE_SPECS`` table near the top of the file so adding a stage
is a one-place change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from img2pxl.core.pipeline import Pipeline
from img2pxl.gui.widgets.palette_picker import PalettePicker


# ---------------------------------------------------------------------------
# Per-stage widget specifications
# ---------------------------------------------------------------------------


@dataclass
class _SliderSpec:
    """Float slider backed by a QDoubleSpinBox for precise entry."""
    key: str         # params dict key
    label: str
    minimum: float
    maximum: float
    step: float
    decimals: int = 2


@dataclass
class _IntSpec:
    key: str
    label: str
    minimum: int
    maximum: int
    step: int = 1


@dataclass
class _ComboSpec:
    key: str
    label: str
    choices: list[tuple[str, Any]]  # (display label, internal value)


@dataclass
class _CheckSpec:
    key: str
    label: str


@dataclass
class _StageSpec:
    title: str                              # group box title
    attr_name: str                          # attribute on Pipeline
    fields: list[Any]                       # list of *Spec instances above
    extras: list[Callable[..., QWidget]] = None  # extra custom widgets, e.g. palette picker


_STAGE_SPECS: list[_StageSpec] = [
    _StageSpec(
        title="Preprocess",
        attr_name="preprocess",
        fields=[
            _SliderSpec("saturation", "Saturation", 0.0, 2.0, 0.05),
            _SliderSpec("contrast",   "Contrast",   0.0, 2.0, 0.05),
            _SliderSpec("sharpen",    "Sharpen",    0.0, 2.0, 0.05),
        ],
    ),
    _StageSpec(
        title="Downscale",
        attr_name="downscale",
        fields=[
            _IntSpec("target_size", "Target grid (longest side, px)", 8, 256),
            _CheckSpec("gamma_correct", "Gamma-correct (linear-light averaging)"),
        ],
    ),
    _StageSpec(
        title="Quantize",
        attr_name="quantize",
        fields=[
            _ComboSpec("method", "Method", [
                ("Median-cut (Pillow)", "median_cut"),
                ("Octree (Pillow)",     "octree"),
                ("K-means (LAB)",       "kmeans"),
                ("Posterize",           "posterize"),
                ("Preset / loaded palette", "palette"),
            ]),
            _IntSpec("num_colors",     "Adaptive: number of colors", 2, 256),
            _IntSpec("posterize_bits", "Posterize: bits per channel", 1, 8),
        ],
        extras=["palette_picker"],  # marker: insert PalettePicker below the fields
    ),
    _StageSpec(
        title="Dither",
        attr_name="dither",
        fields=[
            _ComboSpec("method", "Method", [
                ("Floyd-Steinberg", "floyd_steinberg"),
                ("Bayer (ordered)", "bayer"),
            ]),
            _ComboSpec("bayer_size", "Bayer matrix size", [
                ("2x2", 2), ("4x4", 4), ("8x8", 8),
            ]),
            _SliderSpec("bayer_strength", "Bayer strength", 0.0, 1.0, 0.05),
        ],
    ),
    _StageSpec(
        title="Edges",
        attr_name="edges",
        fields=[
            _SliderSpec("threshold", "Edge threshold", 0.0, 1.0, 0.05),
            _SliderSpec("darken",    "Edge darken (0=black, 1=none)", 0.0, 1.0, 0.05),
        ],
    ),
    _StageSpec(
        title="Outline",
        attr_name="outline",
        fields=[
            _SliderSpec("darken", "Outline darken (0=black, 1=none)", 0.0, 1.0, 0.05),
        ],
    ),
]


# ---------------------------------------------------------------------------
# The panel itself
# ---------------------------------------------------------------------------


class ControlsPanel(QScrollArea):
    """Scrollable column of per-stage group boxes.

    Emits ``params_changed`` whenever any widget changes value or any
    group's checkbox toggles. The controller listens for that signal and
    re-runs the pipeline.
    """

    params_changed = Signal()

    def __init__(self, pipeline: Pipeline, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self._pipeline = pipeline

        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(8, 8, 8, 8)

        # Keep references to the palette picker so we can wire its
        # palette_changed signal into the quantize stage's params dict.
        self._palette_picker: PalettePicker | None = None

        for spec in _STAGE_SPECS:
            group = self._build_group(spec)
            container_layout.addWidget(group)

        container_layout.addStretch(1)
        self.setWidget(container)

        # The minimum width is just enough that double-spin boxes and combo
        # text don't get clipped on a typical Qt theme.
        self.setMinimumWidth(360)

    # ------------------------------------------------------------------
    # Group construction
    # ------------------------------------------------------------------

    def _build_group(self, spec: _StageSpec) -> QGroupBox:
        stage = getattr(self._pipeline, spec.attr_name)

        group = QGroupBox(spec.title)
        group.setCheckable(True)
        group.setChecked(bool(stage.enabled))
        # The checkable-group-box checkbox doubles as the stage enable flag.
        group.toggled.connect(lambda checked, s=stage: self._on_enable_toggled(s, checked))

        form = QFormLayout(group)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        for field in spec.fields:
            label, widget = self._build_field(stage, field)
            form.addRow(label, widget)

        # The quantize group gets an embedded palette picker; we route its
        # palette into stage.params["palette"].
        if spec.extras and "palette_picker" in spec.extras:
            picker = PalettePicker()
            picker.palette_changed.connect(
                lambda arr, s=stage: self._on_palette_changed(s, arr)
            )
            # Initialize stage.params with the default palette so users who
            # never touch the picker still get something sensible.
            stage.params["palette"] = picker.current_palette()
            form.addRow("", picker)
            self._palette_picker = picker

        return group

    def _build_field(self, stage: Any, field: Any) -> tuple[str, QWidget]:
        if isinstance(field, _SliderSpec):
            widget = self._build_float_slider(stage, field)
        elif isinstance(field, _IntSpec):
            widget = self._build_int_spinbox(stage, field)
        elif isinstance(field, _ComboSpec):
            widget = self._build_combo(stage, field)
        elif isinstance(field, _CheckSpec):
            widget = self._build_check(stage, field)
        else:  # pragma: no cover — internal invariant
            raise TypeError(f"Unknown field spec type: {type(field)!r}")
        return field.label, widget

    # ------------------------------------------------------------------
    # Field builders
    # ------------------------------------------------------------------

    def _build_float_slider(self, stage: Any, spec: _SliderSpec) -> QWidget:
        # Qt's QSlider is integer-only, so we use a slider+spinbox pair: the
        # spinbox is the source of truth (precise), the slider mirrors it
        # for fast scrubbing.
        slider = QSlider(Qt.Orientation.Horizontal)
        steps = int(round((spec.maximum - spec.minimum) / spec.step))
        slider.setRange(0, steps)
        spinbox = QDoubleSpinBox()
        spinbox.setRange(spec.minimum, spec.maximum)
        spinbox.setSingleStep(spec.step)
        spinbox.setDecimals(spec.decimals)
        current = float(stage.params.get(spec.key, spec.minimum))
        spinbox.setValue(current)
        slider.setValue(int(round((current - spec.minimum) / spec.step)))

        # Slider -> spinbox (without recursing).
        def on_slider(value: int) -> None:
            new = spec.minimum + value * spec.step
            spinbox.blockSignals(True)
            spinbox.setValue(new)
            spinbox.blockSignals(False)
            stage.params[spec.key] = new
            self.params_changed.emit()

        # Spinbox -> slider (without recursing).
        def on_spinbox(value: float) -> None:
            slider.blockSignals(True)
            slider.setValue(int(round((value - spec.minimum) / spec.step)))
            slider.blockSignals(False)
            stage.params[spec.key] = value
            self.params_changed.emit()

        slider.valueChanged.connect(on_slider)
        spinbox.valueChanged.connect(on_spinbox)

        container = QWidget()
        h = QHBoxLayout(container)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(slider, 1)
        h.addWidget(spinbox)
        return container

    def _build_int_spinbox(self, stage: Any, spec: _IntSpec) -> QWidget:
        sb = QSpinBox()
        sb.setRange(spec.minimum, spec.maximum)
        sb.setSingleStep(spec.step)
        sb.setValue(int(stage.params.get(spec.key, spec.minimum)))

        def on_change(value: int) -> None:
            stage.params[spec.key] = value
            self.params_changed.emit()

        sb.valueChanged.connect(on_change)
        return sb

    def _build_combo(self, stage: Any, spec: _ComboSpec) -> QWidget:
        combo = QComboBox()
        for label, value in spec.choices:
            combo.addItem(label, value)
        current = stage.params.get(spec.key, spec.choices[0][1])
        for i in range(combo.count()):
            if combo.itemData(i) == current:
                combo.setCurrentIndex(i)
                break

        def on_change(index: int) -> None:
            stage.params[spec.key] = combo.itemData(index)
            self.params_changed.emit()

        combo.currentIndexChanged.connect(on_change)
        return combo

    def _build_check(self, stage: Any, spec: _CheckSpec) -> QWidget:
        cb = QCheckBox()
        cb.setChecked(bool(stage.params.get(spec.key, False)))

        def on_toggle(checked: bool) -> None:
            stage.params[spec.key] = checked
            self.params_changed.emit()

        cb.toggled.connect(on_toggle)
        return cb

    # ------------------------------------------------------------------
    # Wiring callbacks
    # ------------------------------------------------------------------

    def _on_enable_toggled(self, stage: Any, checked: bool) -> None:
        stage.enabled = bool(checked)
        self.params_changed.emit()

    def _on_palette_changed(self, stage: Any, arr: Any) -> None:
        stage.params["palette"] = arr
        self.params_changed.emit()
