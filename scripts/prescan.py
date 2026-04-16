"""Pre-scan estimation script for OneDrive migration.

Runs locally against an rclone lsjson file listing to estimate how many files
will be classified as documents vs. photos, enabling Gemini API cost estimation
before running the full migration.

Uses only Python standard library + shared patterns module (no external deps).
"""

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

# Ensure scripts/ is on the import path when run as a script
sys.path.insert(0, str(Path(__file__).resolve().parent))

from patterns import is_image_extension, matches_document_pattern


@dataclass
class PreScanSummary:
    """Summary of pre-scan categorization results."""

    documents: list[str] = field(default_factory=list)
    potential_photos: list[str] = field(default_factory=list)
    others: list[str] = field(default_factory=list)
    total: int = 0


def load_file_list(json_path: str) -> list[dict]:
    """Load rclone lsjson output from a JSON file."""
    with open(json_path, "r", encoding="utf-8") as f:
        return json.load(f)


def categorize_file(entry: dict) -> str:
    """Categorize a single rclone lsjson entry.

    Returns one of: 'document', 'potential_photo', 'other'.
    Uses the same shared patterns as classifier.py Pass 1.
    """
    filepath = entry.get("Path", "")
    if matches_document_pattern(filepath):
        return "document"
    if is_image_extension(filepath):
        return "potential_photo"
    return "other"


def run_prescan(json_path: str, save_photos: bool = False) -> PreScanSummary:
    """Run pre-scan categorization and optionally save potential_photos.txt."""
    entries = load_file_list(json_path)
    summary = PreScanSummary()

    for entry in entries:
        # Skip directories
        if entry.get("IsDir", False):
            continue
        category = categorize_file(entry)
        filepath = entry.get("Path", "")
        if category == "document":
            summary.documents.append(filepath)
        elif category == "potential_photo":
            summary.potential_photos.append(filepath)
        else:
            summary.others.append(filepath)

    summary.total = len(summary.documents) + len(summary.potential_photos) + len(summary.others)

    if save_photos and summary.potential_photos:
        with open("potential_photos.txt", "w", encoding="utf-8") as f:
            for path in summary.potential_photos:
                f.write(path + "\n")

    return summary


def print_summary(summary: PreScanSummary) -> None:
    """Print counts and percentages for each category."""
    total = summary.total
    if total == 0:
        print("No files found.")
        return

    doc_pct = len(summary.documents) / total * 100
    photo_pct = len(summary.potential_photos) / total * 100
    other_pct = len(summary.others) / total * 100

    print(f"Total files: {total}")
    print(f"  Documents:        {len(summary.documents):>6}  ({doc_pct:.1f}%)")
    print(f"  Potential Photos: {len(summary.potential_photos):>6}  ({photo_pct:.1f}%)")
    print(f"  Others:           {len(summary.others):>6}  ({other_pct:.1f}%)")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Pre-scan OneDrive file listing to estimate migration categories."
    )
    parser.add_argument("json_path", help="Path to rclone lsjson output file")
    parser.add_argument(
        "--save-photos",
        action="store_true",
        help="Save potential photo paths to potential_photos.txt",
    )
    args = parser.parse_args()

    summary = run_prescan(args.json_path, save_photos=args.save_photos)
    print_summary(summary)


if __name__ == "__main__":
    main()
