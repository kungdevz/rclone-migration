"""Album organizer — determines Google Photos album placement for each photo.

Extracts date from EXIF metadata (via exifread, with Pillow fallback) or
falls back to file modification time. Returns album names in "YYYY-MM" format.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


def get_photo_date(filepath: Path) -> str:
    """Extract the photo date and return it as ``"YYYY-MM"``.

    Strategy:
    1. Try ``exifread`` for EXIF ``DateTimeOriginal``.
    2. Fall back to Pillow's EXIF interface.
    3. Fall back to file modification time (``st_mtime``).
    """
    date = _date_from_exifread(filepath)
    if date is None:
        date = _date_from_pillow(filepath)
    if date is None:
        date = _date_from_mtime(filepath)
    return f"{date.year:04d}-{date.month:02d}"


def get_album_path(date_str: str) -> str:
    """Convert a ``"YYYY-MM"`` date string to a Google Photos album path."""
    return f"album/{date_str}"


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------

def _date_from_exifread(filepath: Path) -> datetime | None:
    """Try to read DateTimeOriginal via exifread."""
    try:
        import exifread

        with open(filepath, "rb") as f:
            tags = exifread.process_file(f, stop_tag="DateTimeOriginal", details=False)
        tag = tags.get("EXIF DateTimeOriginal")
        if tag:
            return datetime.strptime(str(tag), "%Y:%m:%d %H:%M:%S")
    except Exception:
        logger.debug("exifread failed for %s", filepath)
    return None


def _date_from_pillow(filepath: Path) -> datetime | None:
    """Try to read DateTimeOriginal via Pillow's EXIF interface."""
    try:
        from PIL import Image
        from PIL.ExifTags import Base as ExifBase

        img = Image.open(filepath)
        exif = img.getexif()
        # Tag 36867 == DateTimeOriginal
        dt_str = exif.get(ExifBase.DateTimeOriginal) or exif.get(36867)
        if dt_str:
            return datetime.strptime(str(dt_str), "%Y:%m:%d %H:%M:%S")
    except Exception:
        logger.debug("Pillow EXIF failed for %s", filepath)
    return None


def _date_from_mtime(filepath: Path) -> datetime:
    """Fall back to file modification time."""
    mtime = filepath.stat().st_mtime
    return datetime.fromtimestamp(mtime)
