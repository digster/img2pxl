"""Tests for img2pxl.core.palettes."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from img2pxl.core.palettes import (
    PRESETS,
    get_preset,
    hex_list_to_array,
    load_palette_file,
)


def test_all_presets_parse_cleanly():
    # Every preset string must be a valid #rrggbb so the GUI never crashes
    # at startup populating the dropdown.
    for name in PRESETS:
        arr = get_preset(name)
        assert arr.dtype == np.uint8
        assert arr.shape[1] == 3
        assert len(arr) > 0


def test_hex_list_to_array_rejects_short_hex():
    with pytest.raises(ValueError):
        hex_list_to_array(["#fff"])  # 3-digit hex unsupported by design


def test_get_preset_unknown_name_raises():
    with pytest.raises(KeyError):
        get_preset("not-a-real-palette")


def test_load_gpl(tmp_path: Path):
    p = tmp_path / "test.gpl"
    p.write_text(
        "GIMP Palette\nName: Test\nColumns: 2\n#\n"
        "  0   0   0\tBlack\n"
        "255 255 255\tWhite\n"
        "128  64  64\n"
    )
    arr = load_palette_file(p)
    assert arr.shape == (3, 3)
    assert tuple(arr[0]) == (0, 0, 0)
    assert tuple(arr[1]) == (255, 255, 255)
    assert tuple(arr[2]) == (128, 64, 64)


def test_load_hex(tmp_path: Path):
    p = tmp_path / "test.hex"
    p.write_text("000000\nffffff\n; comment line\n#ff8800\n")
    arr = load_palette_file(p)
    assert arr.shape == (3, 3)
    assert tuple(arr[1]) == (255, 255, 255)
    assert tuple(arr[2]) == (255, 136, 0)


def test_load_unknown_extension_raises(tmp_path: Path):
    p = tmp_path / "test.xyz"
    p.write_text("")
    with pytest.raises(ValueError):
        load_palette_file(p)
