"""Centralized regex patterns for file classification.

Shared by both the migration classifier (Pass 1) and the pre-scan estimator
to guarantee classification equivalence (Property 9).
"""

import re
from pathlib import Path

# ---------------------------------------------------------------------------
# Bank slip / financial document indicators (English + Thai)
# ---------------------------------------------------------------------------
BANK_SLIP_PATTERNS: list[re.Pattern] = [
    re.compile(r"(?:bank|slip|transfer|receipt|payment)", re.IGNORECASE),
    re.compile(r"(?:k-plus|scb|kbank)", re.IGNORECASE),
    re.compile(r"(?:สลิป|โอนเงิน|ใบเสร็จ|ธนาคาร)"),
]

# ---------------------------------------------------------------------------
# Screenshot indicators (English + Thai)
# ---------------------------------------------------------------------------
SCREENSHOT_PATTERNS: list[re.Pattern] = [
    re.compile(r"(?:screenshot|screen\s*shot)", re.IGNORECASE),
    re.compile(r"(?:หน้าจอ|ภาพหน้าจอ)"),
]

# ---------------------------------------------------------------------------
# Scanned document / generic document indicators
# ---------------------------------------------------------------------------
SCAN_DOC_PATTERNS: list[re.Pattern] = [
    re.compile(r"(?:scan|doc|document|pdf)", re.IGNORECASE),
]

# All document indicator patterns combined
ALL_DOCUMENT_PATTERNS: list[re.Pattern] = (
    BANK_SLIP_PATTERNS + SCREENSHOT_PATTERNS + SCAN_DOC_PATTERNS
)

# ---------------------------------------------------------------------------
# Recognized image extensions
# ---------------------------------------------------------------------------
IMAGE_EXTENSIONS: set[str] = {
    ".jpg", ".jpeg", ".png", ".heic", ".heif", ".tiff", ".tif",
    ".raw", ".cr2", ".nef", ".arw", ".dng",
}


def matches_document_pattern(filepath: str) -> bool:
    """Return True if *filepath* (full path or filename) matches any document indicator."""
    for pattern in ALL_DOCUMENT_PATTERNS:
        if pattern.search(filepath):
            return True
    return False


def is_image_extension(filepath: str) -> bool:
    """Return True if the file has a recognized image extension."""
    return Path(filepath).suffix.lower() in IMAGE_EXTENSIONS
