"""Image loader.

Two entry points, sharing one normalization pass:

* :func:`load_image` — single-frame; the loader downstream pipeline code
  has always called. Multi-frame inputs collapse to their first frame
  with a logged warning, preserving the existing contract.
* :func:`load_image_sequence` — every frame of a multi-frame input,
  each independently normalized and detached from the source. Used by
  the GUI's animation path. Single-frame inputs return a one-element
  list so callers don't have to special-case detection at this layer.

After either entry point, downstream code can assume each returned
image has ``mode in {"RGB", "RGBA"}``.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageSequence

log = logging.getLogger(__name__)


def _normalize_mode(img: Image.Image) -> Image.Image:
    """Coerce a Pillow image into RGB or RGBA mode.

    Pillow accepts a zoo of input modes (``P``, ``L``, ``LA``, ``CMYK``,
    ``YCbCr``…). The pipeline downstream of this point only needs to
    handle two of them, so we collapse everything else here.
    """
    has_alpha = (
        img.mode in ("RGBA", "LA")
        or (img.mode == "P" and "transparency" in img.info)
    )
    target_mode = "RGBA" if has_alpha else "RGB"
    if img.mode != target_mode:
        img = img.convert(target_mode)
    # Pillow keeps a file handle open via lazy loading; .load() materializes
    # the pixel data so the file can be safely closed by the caller.
    img.load()
    return img


def load_image(path: str | Path) -> Image.Image:
    """Open ``path`` and return a normalized RGB / RGBA Pillow image.

    Multi-frame inputs (animated GIFs, multipage TIFFs) collapse to the
    first frame with a warning — the original single-image contract is
    preserved. Use :func:`load_image_sequence` to access every frame.
    """
    path = Path(path)
    img = Image.open(path)

    # ImageSequence.Iterator yields *references* to the source image with
    # the frame cursor moved — the returned object still reports
    # n_frames > 1, which is brittle. We materialize the first frame into
    # a standalone image so it is fully detached from the multi-frame
    # source.
    n_frames = getattr(img, "n_frames", 1)
    if n_frames > 1:
        log.warning("%s has %d frames; using only the first.", path, n_frames)
        img.seek(0)
        first = next(iter(ImageSequence.Iterator(img)))
        img = first.copy()

    return _normalize_mode(img)


def load_image_sequence(path: str | Path) -> list[Image.Image]:
    """Return every frame of ``path`` as an independent RGB/RGBA image.

    Each frame is ``.copy()``'d off the iterator before normalization
    because :class:`PIL.ImageSequence.Iterator` yields views that share
    the source image's frame cursor — without the copy, all returned
    references would point at the *last* frame.

    Single-frame inputs return a single-element list, so callers can
    treat animated and static inputs uniformly once they decide to take
    the sequence path.
    """
    path = Path(path)
    src = Image.open(path)
    frames: list[Image.Image] = []
    for raw_frame in ImageSequence.Iterator(src):
        frames.append(_normalize_mode(raw_frame.copy()))
    return frames
