"""Native Aseprite (.aseprite) document exporter.

Writes a single-frame, single-layer Aseprite document at 32-bit RGBA color
depth with an embedded "new palette" chunk so the file's Swatches panel
opens pre-populated. The Aseprite spec lives at:
https://github.com/aseprite/aseprite/blob/main/docs/ase-file-specs.md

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

The writer is intentionally split into small per-chunk helpers because the
format has three independent backfill points (file size, frame size,
per-chunk size). Carving along the spec's own seams makes each helper map
1:1 to a section of the official document.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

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


# ---------------------------------------------------------------------------
# Top-level entry point — kept tiny: it just stitches helpers in spec order.
# ---------------------------------------------------------------------------


def write(image: Image.Image, path: str | Path, **_: object) -> None:
    """Write *image* as a single-frame Aseprite document at ``path``."""
    rgba = image.convert("RGBA")  # spec demands 4 channels at color_depth=32
    width, height = rgba.size

    palette = _extract_unique_rgba(rgba)

    # Chunk order does not matter to Aseprite, but palette-before-layer-
    # before-cel is the convention used by Aseprite's own writer and makes
    # `hexdump`ing the file easier to follow alongside the spec.
    chunks = [
        _build_palette_chunk(palette),
        _build_layer_chunk("Layer 1"),
        _build_cel_chunk(rgba, width, height),
    ]

    frame = _build_frame(chunks)
    header = _build_header(width, height, num_colors=len(palette))

    blob = header + frame
    blob = _backfill_file_size(blob)
    Path(path).write_bytes(blob)


# ---------------------------------------------------------------------------
# Unique-color extraction
#
# We deliberately do NOT import ``palette._extract_palette`` from the sibling
# module: that helper drops alpha and returns an (N, 3) array, but the
# Aseprite new-palette chunk wants 4 bytes (R, G, B, A) per entry. Reusing it
# would either force us to re-stitch an alpha column or to change its public
# contract — both worse than keeping a small local copy here. The
# architecture rule "each exporter is independently importable" is also
# preserved by this duplication.
# ---------------------------------------------------------------------------


def _extract_unique_rgba(image: Image.Image) -> np.ndarray:
    """Return the image's distinct RGBA colors as an (N, 4) uint8 array.

    Fully-transparent pixels are excluded because their RGB carries no
    meaningful palette information (and Aseprite hides them in Swatches
    anyway).  First-appearance order is preserved so the most common colors
    sort to the front — matches what users expect from "auto" palettes.
    """
    rgba = np.asarray(image, dtype=np.uint8).reshape(-1, 4)
    visible = rgba[rgba[:, 3] > 0]
    if len(visible) == 0:
        return np.zeros((0, 4), dtype=np.uint8)
    _, idx = np.unique(visible, axis=0, return_index=True)
    order = np.sort(idx)
    return visible[order]


# ---------------------------------------------------------------------------
# Header — 128 bytes, all little-endian. Layout per spec section "Header".
# ---------------------------------------------------------------------------


def _build_header(width: int, height: int, num_colors: int) -> bytes:
    """Build the 128-byte file header. ``file_size`` is left as 0 for the
    caller to backfill after the rest of the file is assembled."""
    buf = bytearray()
    buf += struct.pack("<I", 0)                    # 0  file_size — backfilled
    buf += struct.pack("<H", _HEADER_MAGIC)        # 4  magic 0xA5E0
    buf += struct.pack("<H", 1)                    # 6  frames = 1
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


def _build_frame(chunks: list[bytes]) -> bytes:
    """Build a frame: 16-byte header followed by all chunk bytes. The
    frame's ``bytes_in_frame`` field is backfilled once the chunks are
    appended so callers cannot accidentally compute it wrong."""
    payload = b"".join(chunks)
    header = bytearray()
    header += struct.pack("<I", 0)               # 0  bytes_in_frame — backfilled
    header += struct.pack("<H", _FRAME_MAGIC)    # 4  magic 0xF1FA
    header += struct.pack("<H", 0xFFFF)          # 6  old chunk count (use new field)
    header += struct.pack("<H", 100)             # 8  frame duration (ms)
    header += b"\x00" * 2                        # 10 reserved
    header += struct.pack("<I", len(chunks))     # 12 new chunk count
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
