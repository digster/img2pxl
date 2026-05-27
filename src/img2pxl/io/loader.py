"""Image loader.

Wraps ``PIL.Image.open`` to normalize every input into a sane shape:

* Animated GIFs / multi-frame TIFFs → first frame only (with a logger warning
  so the caller knows).
* Palette mode (``P``) → ``RGB`` or ``RGBA`` depending on transparency.
* Grayscale (``L``, ``LA``) → ``RGB`` / ``RGBA`` so the rest of the codebase
  only ever sees three-or-four-channel uint8 data.
* CMYK / YCbCr / etc. → ``RGB``.

After this loader, downstream code can assume ``image.mode in {"RGB", "RGBA"}``.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageSequence

log = logging.getLogger(__name__)


def load_image(path: str | Path) -> Image.Image:
    """Open ``path`` and return a normalized RGB / RGBA Pillow image."""
    path = Path(path)
    img = Image.open(path)

    # If the image has multiple frames (animated GIF, multipage TIFF), just
    # take the first one. img2pxl is a single-image tool by design.
    #
    # ImageSequence.Iterator yields *references* to the source image with the
    # frame cursor moved — the returned object still reports n_frames > 1,
    # which is brittle. We materialize the first frame into a standalone
    # image by going through getdata()/frombytes so the result is fully
    # detached from the multi-frame source.
    n_frames = getattr(img, "n_frames", 1)
    if n_frames > 1:
        log.warning("%s has %d frames; using only the first.", path, n_frames)
        img.seek(0)
        first = next(iter(ImageSequence.Iterator(img)))
        img = first.copy()  # detach from the multi-frame source

    # Decide the target mode.
    has_alpha = (
        img.mode in ("RGBA", "LA")
        or (img.mode == "P" and "transparency" in img.info)
    )
    target_mode = "RGBA" if has_alpha else "RGB"

    if img.mode != target_mode:
        img = img.convert(target_mode)

    # Pillow keeps a file handle open via lazy loading; .load() materializes
    # the pixel data so we can safely close the file by letting it go out of
    # scope at the caller.
    img.load()
    return img
