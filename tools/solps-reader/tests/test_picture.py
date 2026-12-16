"""The pixels of a picture file as one byte string: the form every
platform reads the same, where the bytes of a PNG file differ by the
zlib that packed them.  The catalog's facts about a picture are facts
of its pixels."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path

from solps_reader import picture

#: a 2 by 2 picture, four opaque pixels: red, green, blue, white
PIXELS = [[(255, 0, 0, 255), (0, 255, 0, 255)],
          [(0, 0, 255, 255), (255, 255, 255, 255)]]
RGBA = bytes(channel for row in PIXELS for pixel in row
             for channel in pixel)


def _write(path: Path, **save: object) -> Path:
    from PIL import Image
    image = Image.frombytes("RGBA", (2, 2), RGBA)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, **save)
    return path


def test_a_picture_is_known_by_its_suffix(tmp_path: Path) -> None:
    assert picture.is_picture(tmp_path / "a.png")
    assert picture.is_picture(tmp_path / "A.PNG")
    assert not picture.is_picture(tmp_path / "a.html")
    assert not picture.is_picture(tmp_path / "index.json")


def test_the_pixels_are_the_rgba_bytes_row_by_row(tmp_path: Path) -> None:
    path = _write(tmp_path / "figures" / "a.png")
    assert picture.rgba(path) == RGBA
    assert picture.facts(path) == {
        "bytes": 16, "md5": hashlib.md5(RGBA).hexdigest()}


def test_the_same_pixels_packed_two_ways_are_one_picture(
        tmp_path: Path) -> None:
    """Each platform's Pillow packs the same pixels with its own zlib:
    the files differ, the picture does not."""
    loose = _write(tmp_path / "loose.png", compress_level=0)
    tight = _write(tmp_path / "tight.png", compress_level=9)
    assert loose.stat().st_size != tight.stat().st_size
    assert picture.facts(loose) == picture.facts(tight)


def test_a_picture_of_another_color_type_reads_the_same_pixels(
        tmp_path: Path) -> None:
    """An RGB file (no alpha channel) reads as the same RGBA pixels as
    the RGBA file of its colors."""
    from PIL import Image
    rgb_bytes = bytes(channel for row in PIXELS for pixel in row
                      for channel in pixel[:3])
    rgb = Image.frombytes("RGB", (2, 2), rgb_bytes)
    path = tmp_path / "rgb.png"
    rgb.save(path)
    opaque = bytes(channel for row in PIXELS for pixel in row
                   for channel in (*pixel[:3], 255))
    assert picture.rgba(path) == opaque
    assert picture.facts(path) == {
        "bytes": 16, "md5": hashlib.md5(opaque).hexdigest()}


def test_a_file_that_is_no_picture_is_refused(tmp_path: Path) -> None:
    import pytest
    stub = tmp_path / "stub.png"
    stub.write_bytes(b"\x89PNG stub")
    with pytest.raises(Exception):
        picture.rgba(stub)


def test_a_known_png_file(tmp_path: Path) -> None:
    """A 1 by 1 PNG, four bytes of pixels."""
    path = tmp_path / "one.png"
    path.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8"
        "z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="))
    assert len(picture.rgba(path)) == 4
