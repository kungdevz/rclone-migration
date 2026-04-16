---
inclusion: auto
---

# EC2 Rclone Migration - Project Standards

## Project Overview

Migrating ~950 GB of files from Microsoft OneDrive to Google Drive and Google Photos using an AWS EC2 instance (Graviton t4g.small ARM64) provisioned via Terraform. Files are classified using a three-pass approach (filename patterns → Tesseract OCR → Gemini Flash API) to route documents to Google Drive and photos to Google Photos albums organized by year/month.

## Tech Stack

- Infrastructure: Terraform (HCL)
- Compute: AWS EC2 t4g.small (Graviton ARM64), Amazon Linux 2023
- Migration tool: rclone (CLI, invoked via Python subprocess)
- Classification script: Python 3
- OCR: Tesseract in lightweight mode (`--oem 0 -l eng`) via `pytesseract`
- AI classification: Google Gemini Flash API via `google-generativeai`
- Image/EXIF handling: `Pillow`, `pillow-heif` (HEIC/HEIF decoding), `exifread`
- Testing: `pytest`, `hypothesis` (property-based testing)

## Python Environment

- Use `.venv` virtual environment for local development and testing
- Activate: `source .venv/bin/activate`
- Install deps: `pip install -r scripts/requirements.txt`
- On EC2: user data script creates venv and installs deps automatically

## File Structure

```text
├── .venv/                       # Python virtual environment (gitignored)
├── README.md                    # Setup guide with step-by-step instructions
├── key/
│   └── ec2-rclone.pem          # SSH key for EC2 access (gitignored)
├── terraform/
│   ├── main.tf                  # EC2, VPC, security group, EBS
│   ├── variables.tf             # Configurable parameters
│   ├── outputs.tf               # Public IP, SSH command
│   ├── terraform.tfvars.example # Template — copy to terraform.tfvars
│   └── terraform.tfvars         # Your secrets (gitignored)
├── scripts/
│   ├── migrate.py               # Main entry point (argparse, logging)
│   ├── patterns.py              # Shared regex patterns (English + Thai)
│   ├── classifier.py            # Three-pass file classification
│   ├── prescan.py               # Local pre-scan estimation (no EC2 needed)
│   ├── album_organizer.py       # EXIF date extraction, album naming
│   ├── summary_reporter.py      # MigrationSummary dataclass, reporting
│   └── requirements.txt         # Python dependencies
├── tests/
│   ├── test_classifier.py       # Unit + property-based tests for classifier
│   ├── test_album_organizer.py  # Unit + property-based tests for album logic
│   └── test_summary.py          # Unit + property-based tests for summary
└── .kiro/specs/ec2-rclone-migration/
    ├── requirements.md
    ├── design.md
    └── tasks.md
```

## Coding Standards

- Python 3.11+ with type hints on all function signatures
- Use `pathlib.Path` instead of string paths
- Use `dataclasses` for data structures
- Use `enum.Enum` for classification types
- Use `logging` module (not print statements) for all output
- Use `subprocess.run()` with `check=True` for rclone calls
- All rclone interactions go through subprocess — no rclone Python bindings

## Authentication

Rclone uses headless OAuth2 configuration via `RCLONE_CONFIG_<REMOTE>_<KEY>` environment variables.

Prerequisite workflow (run locally before `terraform apply`):

1. `rclone authorize "onedrive"` → copy JSON token
2. `rclone authorize "drive"` → copy JSON token
3. `rclone authorize "google photos" -- "CLIENT_ID" "CLIENT_SECRET"` → copy JSON token
4. `cp terraform/terraform.tfvars.example terraform/terraform.tfvars`
5. Paste tokens into `terraform.tfvars`
6. Terraform passes tokens to EC2 as environment variables

No interactive `rclone config` is needed on the EC2 instance. See `README.md` for full details including Google Cloud Console setup for Photos API.

## Classification Patterns

Regex patterns are centralized in `patterns.py` and shared between `classifier.py` and `prescan.py`.

English keywords: bank, slip, transfer, receipt, payment, k-plus, scb, kbank, screenshot, screen shot, scan, doc, document, pdf
Thai keywords: สลิป, โอนเงิน, ใบเสร็จ, ธนาคาร, หน้าจอ, ภาพหน้าจอ

## Classification Thresholds

- OCR text threshold: 50+ characters → document
- OCR uncertainty range: 10-49 characters → send to Gemini API
- OCR low text: <10 characters → photo
- Gemini API failure fallback: classify as photo

## Terraform Standards

- Use `t4g.small` Graviton ARM64 instance
- Amazon Linux 2023 ARM64 AMI
- 30 GB gp3 EBS with delete_on_termination
- Tag all resources with `project = "ec2-rclone-migration"`
- Security group: SSH inbound (port 22), all outbound

## Testing Standards

- Property-based tests use `hypothesis` with `@settings(max_examples=100)`
- All correctness properties from the design doc must have corresponding PBT tests
- Use `pytest` as the test runner
- Mock external services (Gemini API, rclone) in unit tests

## Spec Reference

- README: #[[file:README.md]]
- Requirements: #[[file:.kiro/specs/ec2-rclone-migration/requirements.md]]
- Design: #[[file:.kiro/specs/ec2-rclone-migration/design.md]]
