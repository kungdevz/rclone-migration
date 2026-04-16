"""Three-pass file classifier for OneDrive → Google Drive / Google Photos migration.

Pass 1: Filename pattern matching (free)
Pass 2: Tesseract OCR analysis (free)
Pass 3: Gemini Flash API vision classification (paid, minimal)
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Iterator

from patterns import matches_document_pattern, is_image_extension

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Enums & data models
# ---------------------------------------------------------------------------

class Classification(Enum):
    DOCUMENT = "document"
    PHOTO = "photo"


class Pass2Result(Enum):
    DOCUMENT = "document"
    PHOTO = "photo"
    UNCERTAIN = "uncertain"


@dataclass
class FileRecord:
    onedrive_path: str
    classification: str          # "document" or "photo"
    classified_by_pass: str      # "pass1", "pass2", or "pass3"
    ocr_char_count: int | None   # None if not OCR'd
    destination_path: str        # e.g. "gphotos:album/2023-01/IMG_001.jpg"


# ---------------------------------------------------------------------------
# OCR thresholds (Requirement 4.8 / 4.9 / 4.10)
# ---------------------------------------------------------------------------
OCR_DOCUMENT_THRESHOLD = 50   # ≥50 chars → DOCUMENT
OCR_PHOTO_CEILING = 10        # <10 chars → PHOTO
# 10-49 chars → UNCERTAIN → advance to Pass 3

# Batch size for controlled processing (Requirement 4.12)
BATCH_SIZE = 75  # middle of 50-100 range

# Gemini rate-limit delay (seconds between API calls)
GEMINI_RATE_LIMIT_DELAY = 0.5

# Temp directory for OCR work
OCR_WORK_DIR = Path(tempfile.gettempdir()) / "ocr_work"


# ---------------------------------------------------------------------------
# Pass 1 — Filename pattern matching (free)
# ---------------------------------------------------------------------------

def classify_pass1(filepath: str) -> Classification | None:
    """Classify by filename/path patterns.

    Returns ``Classification.DOCUMENT`` when a document indicator is found,
    ``Classification.DOCUMENT`` for non-image extensions,
    or ``None`` when the file is an image that needs Pass 2.
    """
    if matches_document_pattern(filepath):
        return Classification.DOCUMENT

    if is_image_extension(filepath):
        return None  # advance to Pass 2

    # Non-image, no pattern match → treat as document (Req 4.6)
    return Classification.DOCUMENT


# ---------------------------------------------------------------------------
# Pass 2 — Tesseract OCR analysis (free)
# ---------------------------------------------------------------------------

def _ocr_char_count(image_path: Path) -> int:
    """Run Tesseract OCR on *image_path* and return the detected character count."""
    import pytesseract
    from PIL import Image

    try:
        import pillow_heif  # noqa: F401 — registers HEIF opener with Pillow
    except ImportError:
        pass

    img = Image.open(image_path)
    text: str = pytesseract.image_to_string(img, config="--oem 0 -l eng")
    return len(text.strip())


def classify_pass2(local_path: Path) -> tuple[Pass2Result, int]:
    """OCR-based classification.

    Returns a ``(result, char_count)`` tuple.
    """
    try:
        char_count = _ocr_char_count(local_path)
    except Exception:
        logger.warning("OCR failed for %s — advancing to Pass 3", local_path)
        return Pass2Result.UNCERTAIN, 0

    if char_count >= OCR_DOCUMENT_THRESHOLD:
        return Pass2Result.DOCUMENT, char_count
    if char_count < OCR_PHOTO_CEILING:
        return Pass2Result.PHOTO, char_count
    return Pass2Result.UNCERTAIN, char_count


# ---------------------------------------------------------------------------
# Pass 3 — Gemini Flash API vision analysis (paid, minimal)
# ---------------------------------------------------------------------------

_GEMINI_PROMPT = (
    "Classify this image as either 'photo' (a real photograph taken by a camera) "
    "or 'document' (a screenshot, scan, receipt, bank slip, or any image of text/documents). "
    "Reply with exactly one word: photo or document."
)


def classify_pass3(local_path: Path, gemini_model) -> Classification:
    """Gemini Flash vision classification. Defaults to PHOTO on failure."""
    try:
        import PIL.Image as PILImage

        img = PILImage.open(local_path)
        time.sleep(GEMINI_RATE_LIMIT_DELAY)  # rate limiting
        response = gemini_model.generate_content([_GEMINI_PROMPT, img])
        answer = response.text.strip().lower()

        if "document" in answer:
            return Classification.DOCUMENT
        return Classification.PHOTO
    except Exception:
        logger.warning("Gemini API failed for %s — defaulting to PHOTO", local_path)
        return Classification.PHOTO


# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------

def classify_file(
    filepath: str,
    local_path: Path | None,
    gemini_model,
) -> tuple[Classification, str, int | None]:
    """Run the three-pass classification pipeline on a single file.

    Parameters
    ----------
    filepath:
        The original OneDrive path (used for Pass 1 pattern matching).
    local_path:
        Path to a local copy of the file (needed for Pass 2/3).
        May be ``None`` if the file was already classified by Pass 1.
    gemini_model:
        A ``google.generativeai.GenerativeModel`` instance (or compatible).

    Returns
    -------
    (classification, classified_by_pass, ocr_char_count)
    """
    # --- Pass 1 ---
    result = classify_pass1(filepath)
    if result is not None:
        return result, "pass1", None

    # Passes 2 & 3 require a local copy
    if local_path is None:
        logger.warning("No local copy for %s — defaulting to PHOTO", filepath)
        return Classification.PHOTO, "pass1", None

    # --- Pass 2 ---
    p2_result, char_count = classify_pass2(local_path)
    if p2_result == Pass2Result.DOCUMENT:
        return Classification.DOCUMENT, "pass2", char_count
    if p2_result == Pass2Result.PHOTO:
        return Classification.PHOTO, "pass2", char_count

    # --- Pass 3 ---
    p3_result = classify_pass3(local_path, gemini_model)
    return p3_result, "pass3", char_count


# ---------------------------------------------------------------------------
# Batch helpers
# ---------------------------------------------------------------------------

def _batched(iterable, n: int) -> Iterator[list]:
    """Yield successive *n*-sized chunks from *iterable*."""
    batch: list = []
    for item in iterable:
        batch.append(item)
        if len(batch) == n:
            yield batch
            batch = []
    if batch:
        yield batch


def _download_file(remote_path: str, dest: Path) -> Path:
    """Download a single file from OneDrive via rclone to *dest*."""
    local = dest / Path(remote_path).name
    subprocess.run(
        ["rclone", "copyto", f"onedrive:{remote_path}", str(local), "--retries", "3"],
        check=True,
        capture_output=True,
    )
    return local


def classify_batch(
    file_paths: list[str],
    gemini_model,
) -> list[tuple[str, Classification, str, int | None]]:
    """Classify a batch of files, downloading as needed for Pass 2/3.

    Temp files are cleaned up after each batch (Req 4.11, 4.12).

    Returns a list of ``(filepath, classification, pass_name, ocr_char_count)`` tuples.
    """
    results: list[tuple[str, Classification, str, int | None]] = []
    work_dir = OCR_WORK_DIR
    work_dir.mkdir(parents=True, exist_ok=True)

    try:
        for fp in file_paths:
            # Try Pass 1 first — no download needed
            p1 = classify_pass1(fp)
            if p1 is not None:
                results.append((fp, p1, "pass1", None))
                continue

            # Need local copy for Pass 2/3
            try:
                local = _download_file(fp, work_dir)
            except Exception:
                logger.warning("Download failed for %s — defaulting to PHOTO", fp)
                results.append((fp, Classification.PHOTO, "pass1", None))
                continue

            try:
                cls, pass_name, chars = classify_file(fp, local, gemini_model)
                results.append((fp, cls, pass_name, chars))
            finally:
                # Immediate cleanup (Req 4.11)
                if local.exists():
                    local.unlink()
    finally:
        # Batch-level cleanup
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)

    return results


def classify_all(
    file_paths: list[str],
    gemini_model,
    batch_size: int = BATCH_SIZE,
) -> list[tuple[str, Classification, str, int | None]]:
    """Classify all files in controlled batches (Req 4.12).

    Returns the full list of classification results.
    """
    all_results: list[tuple[str, Classification, str, int | None]] = []
    for batch in _batched(file_paths, batch_size):
        batch_results = classify_batch(batch, gemini_model)
        all_results.extend(batch_results)
        logger.info("Classified batch of %d files (%d total)", len(batch), len(all_results))
    return all_results
