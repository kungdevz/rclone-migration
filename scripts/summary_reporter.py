"""Migration summary reporter.

Tracks counters throughout migration and outputs a formatted final report.
"""

from dataclasses import dataclass, field


@dataclass
class MigrationSummary:
    """Tracks all migration statistics across classification passes and transfers."""

    total_files: int = 0
    pass1_documents: int = 0
    pass2_reclassified: int = 0
    pass2_confirmed_photos: int = 0
    pass3_classified: int = 0
    pass3_documents: int = 0
    pass3_photos: int = 0
    photos_no_pass3: int = 0
    gdrive_success: int = 0
    gphotos_success: int = 0
    transfer_failures: list[str] = field(default_factory=list)
    ocr_failures: list[str] = field(default_factory=list)
    gemini_failures: list[str] = field(default_factory=list)
    gemini_api_calls: int = 0
    gemini_estimated_cost_usd: float = 0.0

    def print_report(self) -> None:
        """Output formatted migration summary to stdout."""
        sep = "=" * 60
        print(sep)
        print("MIGRATION SUMMARY")
        print(sep)

        # Total files
        print(f"Total files processed: {self.total_files}")
        print()

        # Per-pass classification counts
        print("Classification Breakdown:")
        print(f"  Pass 1 (filename patterns) documents: {self.pass1_documents}")
        print(f"  Pass 2 (OCR) reclassified to document: {self.pass2_reclassified}")
        print(f"  Pass 2 (OCR) confirmed as photo:       {self.pass2_confirmed_photos}")
        print(f"  Pass 3 (Gemini) classified:            {self.pass3_classified}")
        print(f"    - documents: {self.pass3_documents}")
        print(f"    - photos:    {self.pass3_photos}")
        print(f"  Photos (no Pass 3 needed):             {self.photos_no_pass3}")
        print()

        # Transfer results
        print("Transfer Results:")
        print(f"  Google Drive successes:  {self.gdrive_success}")
        print(f"  Google Photos successes: {self.gphotos_success}")
        print(f"  Transfer failures:       {len(self.transfer_failures)}")
        if self.transfer_failures:
            for path in self.transfer_failures:
                print(f"    - {path}")
        print()

        # OCR failures
        print(f"OCR Failures: {len(self.ocr_failures)}")
        if self.ocr_failures:
            for path in self.ocr_failures:
                print(f"  - {path}")
        print()

        # Gemini API failures
        print(f"Gemini API Failures: {len(self.gemini_failures)}")
        if self.gemini_failures:
            for path in self.gemini_failures:
                print(f"  - {path}")
        print()

        # Gemini API usage and cost
        print("Gemini API Usage:")
        print(f"  API calls made:    {self.gemini_api_calls}")
        print(f"  Estimated cost:    ${self.gemini_estimated_cost_usd:.4f}")
        print(sep)
