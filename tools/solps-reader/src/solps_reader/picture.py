"""The pixels of a picture file, as one byte string.

The catalog paints its pictures with matplotlib and writes them as
PNG files.  The PIXELS are the same on every platform that runs the
same matplotlib; the BYTES of the PNG file are not (each platform's
Pillow packs the same pixels with its own zlib).  So every fact the
catalog keeps about a picture is a fact of its pixels: the expected
manifest (:mod:`solps_reader.expected_manifest`) hashes a picture by
the sha256 of its pixels, and the builders' file entries
(``catalog/build_manifests.py``) carry the size and the md5 of its
pixels.  A file that is not a picture is counted by its bytes, as
before.

The pixels are read as RGBA, four bytes a pixel, row by row from the
top: the one form every decoder gives for a PNG, whatever its color
type.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

#: the suffixes the catalog paints in (a file of another kind is
#: counted by its bytes)
PICTURE_SUFFIXES = (".png",)


def is_picture(path: Path | str) -> bool:
    return Path(path).suffix.lower() in PICTURE_SUFFIXES


def rgba(path: Path | str) -> bytes:
    """The decoded pixels of a picture, RGBA, four bytes a pixel."""
    from PIL import Image
    with Image.open(path) as image:
        return image.convert("RGBA").tobytes()


def facts(path: Path | str) -> dict:
    """What a picture is, by its pixels: the number of bytes of RGBA
    data (four a pixel) and its md5: the entry a builder records for a
    picture, where a file of another kind carries its size and the md5
    of its bytes."""
    data = rgba(path)
    return {"bytes": len(data),
            "md5": hashlib.md5(data).hexdigest()}
