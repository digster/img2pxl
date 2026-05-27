"""Native Aseprite (.aseprite) document exporter.

Writes a single- or multi-frame Aseprite document at 32-bit RGBA color
depth with an embedded "new palette" chunk so the file's Swatches panel
opens pre-populated. The Aseprite spec lives at:
https://github.com/aseprite/aseprite/blob/main/docs/ase-file-specs.md

Two entry points share one set of chunk-building helpers:

* :func:`write` — single frame (the original; signature preserved for the
  existing exporter registry contract).
* :func:`write_animated` — N frames. Emits the palette + layer chunks
  **only on the first frame** (layers and palettes are document-scoped
  in Aseprite); subsequent frames carry only a cel chunk each.

Three traps worth remembering when touching this file
-----------------------------------------------------

1. **Endianness is LITTLE everywhere** — every ``struct`` call uses ``"<"``.
   The sibling ``.ase`` (Adobe Swatch Exchange) exporter in
   ``palette.py`` is *big*-endian, which makes copy-pasting from one file
   to the other an easy way to ship a corrupt header.

2. **Chunk size is INCLUSIVE** — the ``chunk_size`` DWORD counts the size
   field itself (4 bytes) and the type tag (2 bytes), so
   ``chunk_size == 6 + len(body)``. ``_wrap_chunk`` centralises this +6 so
   no other helper ever has to think about it.

3. **Targets Aseprite 1.3+** — the cel chunk layout used here includes the
   ``z_index`` SHORT and leaves 5 reserved bytes. Pre-1.3 Aseprite used 7
   reserved bytes and no ``z_index``. Dropping ``z_index`` and using 7
   reserved bytes is a one-line change in ``_build_cel_chunk`` if older
   compatibility is ever required.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import Sequence

import numpy as np
from PIL import Image

# ---------------------------------------------------------------------------
# Chunk type constants — pulled out so the spec references stay readable.
# ---------------------------------------------------------------------------

_CHUNK_LAYER = 0x2004
_CHUNK_CEL = 0x2005
_CHUNK_NEW_PALETTE = 0x2019

_HEADER_MAGIC = 0xA5E0
_FRAME_MAGIC = 0xF1FA

_COLOR_DEPTH_RGBA = 32
_CEL_TYPE_COMPRESSED_IMAGE = 2

_DEFAULT_FRAME_MS = 100


# ---------------------------------------------------------------------------
# Top-level entry points
# ---------------------------------------------------------------------------


def write(image: Image.Image, path: str | Path, **_: object) -> None:
    """Write *image* as a single-frame Aseprite document at ``path``.

    Thin wrapper over :func:`write_animated` — kept as a distinct symbol so
    the existing exporter registry (``writer(image, path, **opts)``) continues
    to work without special-casing.
    """
    write_animated([image], path, frame_ms=_DEFAULT_FRAME_MS)


def write_animated(
    frames: Sequence[Image.Image],
    path: str | Path,
    frame_ms: int | Sequence[int] = _DEFAULT_FRAME_MS,
    palette: np.ndarray | None = None,
) -> None:
    """Write a multi-frame Aseprite document at ``path``.

    Parameters
    ----------
    frames:
        Non-empty sequence of Pillow images. All frames must share the
        same dimensions — Aseprite stores width/height once in the file
        header, so size-varying inputs would corrupt the cel positioning.
    frame_ms:
        Either an ``int`` (same duration for every frame) or a list of
        ints (one entry per frame). Mismatched list length raises.
    palette:
        Optional ``(N, 3) uint8`` or ``(N, 4) uint8`` palette. If given,
        used verbatim for the on-disk new-palette chunk (alpha defaults
        to 255 for the RGB-only case). If omitted, we derive a palette
        by extracting unique RGBA colors from the union of all frames —
        roughly matching the single-frame writer's behavior generalized
        across time.
    """
    if not frames:
        raise ValueError("write_animated: frames must be non-empty")

    # Validate frame sizes. Aseprite's header carries one width/height for
    # the whole document; we honor that rather than silently truncating.
    rgba_frames = [f.convert("RGBA") for f in frames]
    width, height = rgba_frames[0].size
    for i, f in enumerate(rgba_frames[1:], start=1):
        if f.size != (width, height):
            raise ValueError(
                f"write_animated: frame {i} has size {f.size}, "
                f"expected {(width, height)} (all frames must match)"
            )

    # Normalize frame durations into a per-frame list.
    if isinstance(frame_ms, int):
        durations = [int(frame_ms)] * len(rgba_frames)
    else:
        durations = [int(d) for d in frame_ms]
        if len(durations) != len(rgba_frames):
            raise ValueError(
                f"write_animated: frame_ms list has {len(durations)} entries, "
                f"expected {len(rgba_frames)}"
            )

    # Build (or accept) the new-palette chunk's color list as (N, 4) uint8.
    palette_rgba = _normalize_palette_to_rgba(palette, rgba_frames)

    # Build all frame blobs. The first frame carries palette + layer + cel;
    # subsequent frames carry only their cel (palettes and layers are
    # document-scoped in Aseprite).
    frame_blobs: list[bytes] = []
    for i, (rgba, duration) in enumerate(zip(rgba_frames, durations, strict=True)):
        chunks: list[bytes] = []
        if i == 0:
            chunks.append(_build_palette_chunk(palette_rgba))
            chunks.append(_build_layer_chunk("Layer 1"))
        chunks.append(_build_cel_chunk(rgba, width, height))
        frame_blobs.append(_build_frame(chunks, duration_ms=duration))

    header = _build_header(
        width, height, num_colors=len(palette_rgba), num_frames=len(rgba_frames)
    )
    blob = header + b"".join(frame_blobs)
    blob = _backfill_file_size(blob)
    Path(path).write_bytes(blob)


# ---------------------------------------------------------------------------
# Palette helpers
# ---------------------------------------------------------------------------


def _normalize_palette_to_rgba(
    palette: np.ndarray | None, rgba_frames: list[Image.Image]
) -> np.ndarray:
    """Resolve the caller-supplied palette (or derive one) to ``(N, 4) uint8``."""
    if palette is None:
        return _extract_unique_rgba_across(rgba_frames)
    arr = np.asarray(palette, dtype=np.uint8)
    if arr.ndim != 2 or arr.shape[1] not in (3, 4):
        raise ValueError(
            f"write_animated: palette must have shape (N, 3) or (N, 4); got {arr.shape}"
        )
    if arr.shape[1] == 3:
        # The new-palette chunk wants 4 bytes per entry; assume opaque.
        alpha = np.full((arr.shape[0], 1), 255, dtype=np.uint8)
        arr = np.concatenate([arr, alpha], axis=1)
    return arr


def _extract_unique_rgba_across(rgba_frames: list[Image.Image]) -> np.ndarray:
    """Return the union of distinct RGBA colors across all frames.

    Fully-transparent pixels are excluded for the same reason the single-
    frame extractor drops them — their RGB carries no meaningful palette
    information and Aseprite hides them in Swatches.
    """
    parts: list[np.ndarray] = []
    for img in rgba_frames:
        arr = np.asarray(img, dtype=np.uint8).reshape(-1, 4)
        visible = arr[arr[:, 3] > 0]
        if len(visible):
            parts.append(visible)
    if not parts:
        return np.zeros((0, 4), dtype=np.uint8)
    stacked = np.concatenate(parts, axis=0)
    _, idx = np.unique(stacked, axis=0, return_index=True)
    order = np.sort(idx)
    return stacked[order]


# ---------------------------------------------------------------------------
# Header — 128 bytes, all little-endian. Layout per spec section "Header".
# ---------------------------------------------------------------------------


def _build_header(width: int, height: int, num_colors: int, num_frames: int = 1) -> bytes:
    """Build the 128-byte file header. ``file_size`` is left as 0 for the
    caller to backfill after the rest of the file is assembled."""
    buf = bytearray()
    buf += struct.pack("<I", 0)                    # 0  file_size — backfilled
    buf += struct.pack("<H", _HEADER_MAGIC)        # 4  magic 0xA5E0
    buf += struct.pack("<H", num_frames)           # 6  frames
    buf += struct.pack("<H", width)                # 8  width
    buf += struct.pack("<H", height)               # 10 height
    buf += struct.pack("<H", _COLOR_DEPTH_RGBA)    # 12 color depth (bits)
    buf += struct.pack("<I", 0)                    # 14 flags
    buf += struct.pack("<H", 100)                  # 18 speed (deprecated ms)
    buf += b"\x00" * 8                             # 20 reserved (DWORD+DWORD)
    buf += struct.pack("<B", 0)                    # 28 transparent index
    buf += b"\x00" * 3                             # 29 ignore
    buf += struct.pack("<H", num_colors)           # 32 num colors (0 means 256)
    buf += struct.pack("<B", 1)                    # 34 pixel width ratio
    buf += struct.pack("<B", 1)                    # 35 pixel height ratio
    buf += struct.pack("<h", 0)                    # 36 grid x (SHORT, signed)
    buf += struct.pack("<h", 0)                    # 38 grid y (SHORT, signed)
    buf += struct.pack("<H", 0)                    # 40 grid width
    buf += struct.pack("<H", 0)                    # 42 grid height
    buf += b"\x00" * 84                            # 44–127 reserved for future
    assert len(buf) == 128, f"aseprite header is {len(buf)} bytes, expected 128"
    return bytes(buf)


# ---------------------------------------------------------------------------
# Frame — 16-byte frame header plus the concatenated chunk bytes.
# ---------------------------------------------------------------------------


def _build_frame(chunks: list[bytes], duration_ms: int = _DEFAULT_FRAME_MS) -> bytes:
    """Build a frame: 16-byte header followed by all chunk bytes. The
    frame's ``bytes_in_frame`` field is backfilled once the chunks are
    appended so callers cannot accidentally compute it wrong."""
    payload = b"".join(chunks)
    header = bytearray()
    header += struct.pack("<I", 0)                  # 0  bytes_in_frame — backfilled
    header += struct.pack("<H", _FRAME_MAGIC)       # 4  magic 0xF1FA
    header += struct.pack("<H", 0xFFFF)             # 6  old chunk count (use new field)
    header += struct.pack("<H", int(duration_ms))   # 8  frame duration (ms)
    header += b"\x00" * 2                           # 10 reserved
    header += struct.pack("<I", len(chunks))        # 12 new chunk count
    assert len(header) == 16, f"aseprite frame header is {len(header)} bytes"

    frame = bytearray(header + payload)
    struct.pack_into("<I", frame, 0, len(frame))
    return bytes(frame)


# ---------------------------------------------------------------------------
# Chunk wrapper — every chunk goes through here so the inclusive +6 size
# rule lives in exactly one place. This is the single biggest
# defect-prevention move in the module.
# ---------------------------------------------------------------------------


def _wrap_chunk(chunk_type: int, body: bytes) -> bytes:
    return struct.pack("<IH", 6 + len(body), chunk_type) + body


# ---------------------------------------------------------------------------
# New Palette chunk (0x2019). No 256-color cap — palette_size is a DWORD.
# ---------------------------------------------------------------------------


def _build_palette_chunk(palette: np.ndarray) -> bytes:
    """Build a 0x2019 "new palette" chunk from an (N, 4) uint8 array."""
    n = len(palette)
    body = bytearray()
    body += struct.pack("<I", n)                # new palette size
    body += struct.pack("<I", 0)                # first index to change
    # `max(n-1, 0)` avoids packing -1 into a DWORD when the palette is empty
    # (e.g. fully-transparent input). Aseprite tolerates last < first cleanly.
    body += struct.pack("<I", max(n - 1, 0))    # last index to change
    body += b"\x00" * 8                         # reserved
    for r, g, b, a in palette:
        body += struct.pack("<H", 0)            # entry flags (0 = no name)
        body += struct.pack("<BBBB", int(r), int(g), int(b), int(a))
    return _wrap_chunk(_CHUNK_NEW_PALETTE, body)


# ---------------------------------------------------------------------------
# Layer chunk (0x2004). One visible normal-mode root layer.
# ---------------------------------------------------------------------------


def _build_layer_chunk(name: str) -> bytes:
    """Build a 0x2004 layer chunk with the given ``name``."""
    name_bytes = name.encode("utf-8")           # spec STRING: WORD length + bytes
    body = bytearray()
    body += struct.pack("<H", 1)                # flags = visible
    body += struct.pack("<H", 0)                # layer type = 0 (normal image)
    body += struct.pack("<H", 0)                # child level = 0 (root)
    body += struct.pack("<H", 0)                # default width — ignored
    body += struct.pack("<H", 0)                # default height — ignored
    body += struct.pack("<H", 0)                # blend mode = normal
    body += struct.pack("<B", 255)              # opacity = fully opaque
    body += b"\x00" * 3                         # reserved
    body += struct.pack("<H", len(name_bytes))  # STRING length (byte length)
    body += name_bytes
    return _wrap_chunk(_CHUNK_LAYER, body)


# ---------------------------------------------------------------------------
# Cel chunk (0x2005). The actual pixel payload, zlib-compressed RGBA rows.
# Layout matches Aseprite 1.3+: z_index SHORT followed by 5 reserved bytes.
# ---------------------------------------------------------------------------


def _build_cel_chunk(rgba: Image.Image, width: int, height: int) -> bytes:
    """Build a 0x2005 cel chunk holding the full image as compressed RGBA."""
    pixel_bytes = np.asarray(rgba, dtype=np.uint8).tobytes()
    compressed = zlib.compress(pixel_bytes)

    body = bytearray()
    body += struct.pack("<H", 0)                                 # layer index
    body += struct.pack("<h", 0)                                 # x position
    body += struct.pack("<h", 0)                                 # y position
    body += struct.pack("<B", 255)                               # opacity
    body += struct.pack("<H", _CEL_TYPE_COMPRESSED_IMAGE)        # cel type
    body += struct.pack("<h", 0)                                 # z-index
    body += b"\x00" * 5                                          # reserved
    body += struct.pack("<H", width)                             # cel width
    body += struct.pack("<H", height)                            # cel height
    body += compressed
    return _wrap_chunk(_CHUNK_CEL, body)


# ---------------------------------------------------------------------------
# Final backfill — the only thing not known until everything else is built.
# ---------------------------------------------------------------------------


def _backfill_file_size(blob: bytes) -> bytes:
    buf = bytearray(blob)
    struct.pack_into("<I", buf, 0, len(buf))
    return bytes(buf)
