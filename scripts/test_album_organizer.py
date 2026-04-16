"""Unit tests for album_organizer module."""

import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image
from PIL.ExifTags import Base as ExifBase

from album_organizer import get_album_path, get_photo_date


YYYY_MM = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])$")


class TestGetAlbumPath:
    def test_basic(self):
        assert get_album_path("2023-01") == "album/2023-01"

    def test_december(self):
        assert get_album_path("2024-12") == "album/2024-12"


class TestGetPhotoDateWithExif:
    def _make_jpeg_with_exif(self, dt_str: str) -> Path:
        img = Image.new("RGB", (10, 10), "red")
        exif = img.getexif()
        exif[ExifBase.DateTimeOriginal] = dt_str
        tmp = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
        img.save(tmp.name, exif=exif.tobytes())
        tmp.close()
        return Path(tmp.name)

    def test_exif_date_extraction(self):
        p = self._make_jpeg_with_exif("2023:06:15 14:30:00")
        try:
            assert get_photo_date(p) == "2023-06"
        finally:
            os.unlink(p)

    def test_exif_january(self):
        p = self._make_jpeg_with_exif("2021:01:01 00:00:00")
        try:
            assert get_photo_date(p) == "2021-01"
        finally:
            os.unlink(p)

    def test_exif_december(self):
        p = self._make_jpeg_with_exif("2022:12:31 23:59:59")
        try:
            assert get_photo_date(p) == "2022-12"
        finally:
            os.unlink(p)


class TestGetPhotoDateMtimeFallback:
    def test_non_image_falls_back_to_mtime(self):
        """A file with no EXIF should use mtime."""
        tmp = tempfile.NamedTemporaryFile(suffix=".txt", delete=False)
        tmp.write(b"hello")
        tmp.close()
        p = Path(tmp.name)
        try:
            result = get_photo_date(p)
            assert YYYY_MM.match(result), f"Expected YYYY-MM, got {result}"
            # Verify it matches the actual mtime
            mtime = datetime.fromtimestamp(p.stat().st_mtime)
            expected = f"{mtime.year:04d}-{mtime.month:02d}"
            assert result == expected
        finally:
            os.unlink(p)

    def test_empty_jpeg_falls_back_to_mtime(self):
        """A JPEG without EXIF should fall back to mtime."""
        img = Image.new("RGB", (10, 10), "green")
        tmp = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
        img.save(tmp.name)  # no exif
        tmp.close()
        p = Path(tmp.name)
        try:
            result = get_photo_date(p)
            assert YYYY_MM.match(result), f"Expected YYYY-MM, got {result}"
        finally:
            os.unlink(p)
