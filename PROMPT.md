# Prompt log

A running history of the prompts that drove this project, in the order they
were issued. Each prompt is recorded verbatim so the design intent can be
reconstructed without re-reading every commit.

---

## 2026-05-27

> We have to create a GUI program based on Python, which takes an input image
> and creates a pixel-art representation of it in various output formats.

Follow-up clarifications (collected via in-session questions):

- GUI framework: **PySide6 (Qt)**.
- Pixelation techniques: all of {downscale + NN upscale, palette quantization,
  dithering (Floyd-Steinberg / Bayer), edge enhancement / outline} plus any
  additional techniques we propose; each must be individually toggleable.
- Output formats: all of {PNG, GIF / animated GIF, SVG with one `<rect>` per
  pixel, palette files (.gpl / .ase / .hex)}; user selects which to write.
- Interaction: **live preview with sliders** (real-time updates as parameters
  change), side-by-side original/preview panes.
