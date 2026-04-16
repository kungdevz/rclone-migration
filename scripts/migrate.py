#!/usr/bin/env python3
"""Migration orchestrator — OneDrive → Google Drive / Google Photos.

Ties together the classifier, album organizer, and summary reporter to
execute a full migration in five phases: Setup → Scan → Classify → Transfer → Report.

Usage::

    python migrate.py                  # run full migration
    python migrate.py --dry-run        # classify only, skip transfers
    python migrate.py --log migration_log.jsonl  # custom log path
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from classifier import (
    BATCH_SIZE,
    Classification,
    FileRecord,
    classify_all,
)
from album_organizer import get_album_path
from summary_reporter import MigrationSummary

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

REQUIRED_ENV_VARS: list[str] = [
    "RCLONE_CONFIG_ONEDRIVE_TYPE",
    "RCLONE_CONFIG_ONEDRIVE_TOKEN",
    "RCLONE_CONFIG_GDRIVE_TYPE",
    "RCLONE_CONFIG_GDRIVE_TOKEN",
    "RCLONE_CONFIG_GPHOTOS_TYPE",
    "RCLONE_CONFIG_GPHOTOS_TOKEN",
    "GEMINI_API_KEY",
]


# ---------------------------------------------------------------------------
# Phase 1: Setup — validate env vars, init Gemini
# ---------------------------------------------------------------------------

def validate_env_vars() -> None:
    """Validate that all required environment variables are set.

    Exits with a clear error listing every missing variable.
    """
    missing = [v for v in REQUIRED_ENV_VARS if not os.environ.get(v)]
    if missing:
        logger.error("Missing required environment variables:")
        for var in missing:
            logger.error("  - %s", var)
        sys.exit(1)


def init_gemini():
    """Configure the Gemini SDK and return a GenerativeModel instance."""
    import google.generativeai as genai

    genai.configure(api_key=os.environ["GEMINI_API_KEY"])
    model = genai.GenerativeModel("gemini-2.0-flash")
    logger.info("Gemini model initialised (gemini-2.0-flash)")
    return model


# ---------------------------------------------------------------------------
# Phase 2: Scan — list OneDrive files via rclone lsjson
# ---------------------------------------------------------------------------

def scan_onedrive() -> list[dict]:
    """Run ``rclone lsjson --recursive onedrive:`` and return file entries.

    Directories are filtered out — only actual files are returned.
    """
    logger.info("Scanning OneDrive (rclone lsjson --recursive onedrive:) …")
    result = subprocess.run(
        ["rclone", "lsjson", "--recursive", "onedrive:"],
        capture_output=True,
        text=True,
        check=True,
    )
    entries: list[dict] = json.loads(result.stdout)
    files = [e for e in entries if not e.get("IsDir", False)]
    logger.info("Scan complete — %d files found (directories excluded)", len(files))
    return files


# ---------------------------------------------------------------------------
# Phase 3: Classify — three-pass classification in batches
# ---------------------------------------------------------------------------

def _date_from_modtime(mod_time: str | None) -> str:
    """Extract ``YYYY-MM`` from an rclone ModTime string (ISO 8601).

    Falls back to current date if parsing fails.
    """
    if mod_time:
        try:
            # rclone ModTime format: "2023-01-15T10:30:00.000000000+00:00"
            dt = datetime.fromisoformat(mod_time.replace("Z", "+00:00"))
            return f"{dt.year:04d}-{dt.month:02d}"
        except (ValueError, TypeError):
            pass
    now = datetime.now()
    return f"{now.year:04d}-{now.month:02d}"


def run_classify(
    files: list[dict],
    gemini_model,
    summary: MigrationSummary,
    log_path: str,
) -> list[FileRecord]:
    """Classify all files and write a JSONL log.

    Returns a list of :class:`FileRecord` instances.
    """
    file_paths = [f["Path"] for f in files]
    # Build a lookup for ModTime by path
    modtime_lookup: dict[str, str | None] = {
        f["Path"]: f.get("ModTime") for f in files
    }

    summary.total_files = len(file_paths)
    logger.info("Classifying %d files in batches of %d …", len(file_paths), BATCH_SIZE)

    results = classify_all(file_paths, gemini_model, batch_size=BATCH_SIZE)

    records: list[FileRecord] = []
    with open(log_path, "w", encoding="utf-8") as log_fh:
        for filepath, classification, pass_name, ocr_chars in results:
            # Determine destination path
            if classification == Classification.DOCUMENT:
                dest = f"gdrive:{filepath}"
            else:
                date_str = _date_from_modtime(modtime_lookup.get(filepath))
                album = get_album_path(date_str)
                filename = Path(filepath).name
                dest = f"gphotos:{album}/{filename}"

            record = FileRecord(
                onedrive_path=filepath,
                classification=classification.value,
                classified_by_pass=pass_name,
                ocr_char_count=ocr_chars,
                destination_path=dest,
            )
            records.append(record)

            # Write JSONL line
            log_fh.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")

            # Update summary counters
            _update_classify_counters(summary, pass_name, classification, ocr_chars)

    logger.info("Classification complete — log written to %s", log_path)
    return records


def _update_classify_counters(
    summary: MigrationSummary,
    pass_name: str,
    classification: Classification,
    ocr_chars: int | None,
) -> None:
    """Increment the appropriate summary counters after classifying one file."""
    if pass_name == "pass1":
        if classification == Classification.DOCUMENT:
            summary.pass1_documents += 1
    elif pass_name == "pass2":
        if classification == Classification.DOCUMENT:
            summary.pass2_reclassified += 1
        else:
            summary.pass2_confirmed_photos += 1
    elif pass_name == "pass3":
        summary.pass3_classified += 1
        summary.gemini_api_calls += 1
        # Gemini Flash pricing: ~$0.00002 per image (approximate)
        summary.gemini_estimated_cost_usd += 0.00002
        if classification == Classification.DOCUMENT:
            summary.pass3_documents += 1
        else:
            summary.pass3_photos += 1


# ---------------------------------------------------------------------------
# Phase 4: Transfer — copy files to Google Drive / Google Photos
# ---------------------------------------------------------------------------

def run_transfer(
    records: list[FileRecord],
    summary: MigrationSummary,
    dry_run: bool = False,
) -> None:
    """Transfer files from OneDrive to their destinations.

    Documents → Google Drive (preserving directory structure).
    Photos    → Google Photos (organised by album/YYYY-MM).
    """
    total = len(records)
    if dry_run:
        logger.info("Dry-run mode — skipping transfers for %d files", total)
        return

    logger.info("Transferring %d files …", total)
    for idx, record in enumerate(records, 1):
        src = f"onedrive:{record.onedrive_path}"
        dest = record.destination_path

        logger.info("[%d/%d] %s → %s", idx, total, src, dest)
        try:
            subprocess.run(
                ["rclone", "copyto", src, dest, "--retries", "3"],
                check=True,
                capture_output=True,
                text=True,
            )
            if record.classification == "document":
                summary.gdrive_success += 1
            else:
                summary.gphotos_success += 1
        except subprocess.CalledProcessError as exc:
            logger.warning("Transfer failed for %s: %s", record.onedrive_path, exc)
            summary.transfer_failures.append(record.onedrive_path)

    logger.info(
        "Transfer complete — GDrive: %d, GPhotos: %d, failures: %d",
        summary.gdrive_success,
        summary.gphotos_success,
        len(summary.transfer_failures),
    )


# ---------------------------------------------------------------------------
# Phase 5: Report
# ---------------------------------------------------------------------------

def run_report(summary: MigrationSummary) -> None:
    """Print the final migration summary."""
    summary.print_report()


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    """Build the argparse CLI parser."""
    parser = argparse.ArgumentParser(
        description="Migrate files from OneDrive to Google Drive / Google Photos.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Classify files but skip the transfer phase.",
    )
    parser.add_argument(
        "--log",
        default="migration_log.jsonl",
        help="Path for the JSONL classification log (default: migration_log.jsonl).",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    """Run the full migration pipeline."""
    # --- CLI ---
    parser = build_parser()
    args = parser.parse_args(argv)

    # --- Logging ---
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    logger.info("=== OneDrive → Google migration started ===")

    # --- Phase 1: Setup ---
    logger.info("Phase 1/5: Setup")
    validate_env_vars()
    gemini_model = init_gemini()

    # --- Phase 2: Scan ---
    logger.info("Phase 2/5: Scan")
    files = scan_onedrive()

    # --- Phase 3: Classify ---
    logger.info("Phase 3/5: Classify")
    summary = MigrationSummary()
    records = run_classify(files, gemini_model, summary, args.log)

    # --- Phase 4: Transfer ---
    logger.info("Phase 4/5: Transfer")
    run_transfer(records, summary, dry_run=args.dry_run)

    # --- Phase 5: Report ---
    logger.info("Phase 5/5: Report")
    run_report(summary)

    logger.info("=== Migration finished ===")


if __name__ == "__main__":
    main()
