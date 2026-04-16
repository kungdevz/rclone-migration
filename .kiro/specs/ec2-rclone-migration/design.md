# Design Document: EC2 Rclone Migration

## Overview

This design describes the architecture for migrating ~950 GB of files from Microsoft OneDrive to Google Drive and Google Photos using an AWS EC2 instance provisioned via Terraform. The system has three main components:

1. **Terraform Infrastructure** — provisions a Graviton t4g.small ARM64 EC2 instance with networking, storage, and software dependencies
2. **Migration Script** — a Python application (`migrate.py`) that orchestrates rclone remote configuration, file classification, and transfer operations
3. **File Classifier** — a three-pass classification pipeline implemented as a Python module that routes files to the correct destination while minimizing Gemini API costs

The migration is a one-time operation: generate OAuth2 tokens locally, provision infrastructure with tokens passed as environment variables, execute the unattended migration, then destroy all resources.

## Prerequisite Workflow (Local Setup)

Before provisioning EC2, the user must complete these steps on their local machine. See `README.md` for detailed instructions.

### Step 1: Install Local Tools

- Install [rclone](https://rclone.org/install/) (for token generation and pre-scan)
- Install [Terraform](https://developer.hashicorp.com/terraform/install)
- Install Python 3.11+ (for pre-scan script)
- Configure AWS CLI (`aws configure`)

### Step 2: Generate OAuth2 Tokens

```bash
# OneDrive — opens browser, sign in to Microsoft, approve access
rclone authorize "onedrive"

# Google Drive — opens browser, sign in to Google, approve access
rclone authorize "drive"

# Google Photos — requires OAuth2 client credentials from Google Cloud Console
rclone authorize "google photos" -- "YOUR_CLIENT_ID" "YOUR_CLIENT_SECRET"
```

Each command outputs a JSON token. Copy each one.

### Step 3: Configure Secrets

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars — paste tokens and Gemini API key
```

### Step 4: (Optional) Run Pre-Scan

```bash
rclone lsjson --recursive onedrive: > onedrive_files.json
source .venv/bin/activate
python scripts/prescan.py onedrive_files.json --save-photos
```

### Step 5: Provision and Migrate

```bash
cd terraform
terraform init && terraform plan && terraform apply
# SSH in and run migration (or it starts automatically via user data)
```

### Step 6: Cleanup

```bash
terraform destroy
```

## Architecture

```mermaid
graph TD
    subgraph "Local Machine"
        TF[Terraform CLI]
        SSH[SSH Client]
        PEM[key/ec2-rclone.pem]
        AUTH[rclone authorize - local OAuth2]
    end

    subgraph "AWS"
        subgraph "VPC (10.0.0.0/16)"
            subgraph "Public Subnet (10.0.1.0/24)"
                EC2[EC2 t4g.small ARM64]
                EBS[30 GB gp3 EBS]
            end
            IGW[Internet Gateway]
            SG[Security Group]
        end
    end

    subgraph "Cloud Storage"
        OD[Microsoft OneDrive]
        GD[Google Drive]
        GP[Google Photos]
        GAPI[Gemini Flash API]
    end

    TF -->|provision with tokens| EC2
    AUTH -->|OAuth2 tokens via env vars| TF
    SSH -->|connect via PEM| EC2
    EC2 --- EBS
    EC2 -->|rclone| OD
    EC2 -->|rclone| GD
    EC2 -->|rclone| GP
    EC2 -->|API calls| GAPI
    EC2 --- IGW
    SG -->|SSH:22 inbound, all outbound| EC2
```

### File Classification Pipeline

```mermaid
flowchart TD
    A[File from OneDrive] --> B{Pass 1: Filename Patterns}
    B -->|"bank/slip/receipt/payment/transfer/สลิป/โอนเงิน/ใบเสร็จ/ธนาคาร/k-plus/scb/kbank"| C[Document]
    B -->|"screenshot/screen shot/หน้าจอ/ภาพหน้าจอ"| C
    B -->|scan/doc/document/pdf| C
    B -->|non-image format| C
    B -->|image file, no pattern match| D{Pass 2: Tesseract OCR}
    D -->|≥50 chars detected| C
    D -->|<10 chars detected| E[Photo]
    D -->|10-49 chars detected| F{Pass 3: Gemini Flash API}
    D -->|OCR failure| F
    F -->|"document"| C
    F -->|"photo"| E
    F -->|API failure| E
    C --> G[Copy to Google Drive]
    E --> H[Upload to Google Photos by Album]
```

## Components and Interfaces

### 1. Terraform Module (`main.tf`, `variables.tf`, `outputs.tf`)

Provisions all AWS infrastructure:

| Resource | Configuration |
| --- | --- |
| `aws_vpc` | CIDR 10.0.0.0/16, project-tagged |
| `aws_subnet` | Public subnet 10.0.1.0/24, auto-assign public IP |
| `aws_internet_gateway` | Attached to VPC |
| `aws_route_table` | Default route 0.0.0.0/0 → IGW |
| `aws_security_group` | Ingress: TCP 22 from 0.0.0.0/0; Egress: all |
| `aws_instance` | t4g.small, AL2023 ARM64 AMI, 30GB gp3 root volume (delete_on_termination=true), user_data installs rclone + tesseract + Python deps |
| `aws_key_pair` | From `key/ec2-rclone.pem` public key |

Outputs:

- `instance_public_ip` — the EC2 public IP
- `ssh_command` — full SSH command: `ssh -i key/ec2-rclone.pem ec2-user@<ip>`

User data script installs:

- `rclone` (latest ARM64 binary from rclone.org)
- `tesseract` + `tesseract-langpack-eng` (from AL2023 repos)
- `python3` + `python3-pip` (from AL2023 repos)
- Python packages via pip: `pytesseract`, `Pillow`, `pillow-heif`, `google-generativeai`, `exifread`

### 2. Migration Script (`migrate.py`)

A Python application executed on the EC2 instance that orchestrates the entire migration. It uses `argparse` for CLI argument parsing and `logging` for structured output.

| Phase | Description |
| --- | --- |
| **Setup** | Validates that `RCLONE_CONFIG_*` environment variables and Gemini API key are present. Skips `rclone config` — proceeds directly to Scan using headless authentication |
| **Scan** | Lists all files from OneDrive remote via `rclone lsjson` |
| **Classify** | Runs three-pass File Classifier on each file |
| **Transfer** | Copies documents to Google Drive, uploads photos to Google Photos by album |
| **Report** | Outputs migration summary with per-pass stats and Gemini cost |

Interface with rclone (via `subprocess.run()`):

- `rclone lsjson --recursive` — lists all OneDrive files with metadata (remotes configured via `RCLONE_CONFIG_*` env vars)
- `rclone copyto` — copies individual files to destinations
- `rclone copy` — bulk copy with `--progress` flag

### 3. Shared Pattern Module (`patterns.py`)

Centralizes all filename/path regex patterns used by both the File Classifier (Pass 1) and the Pre-Scan Script. This ensures classification consistency between pre-scan estimation and actual migration.

```python
import re

# Bank slip / financial document indicators (English + Thai)
BANK_SLIP_PATTERNS: list[re.Pattern] = [
    re.compile(r"(?:bank|slip|transfer|receipt|payment)", re.IGNORECASE),
    re.compile(r"(?:k-plus|scb|kbank)", re.IGNORECASE),
    re.compile(r"(?:สลิป|โอนเงิน|ใบเสร็จ|ธนาคาร)"),
]

# Screenshot indicators (English + Thai)
SCREENSHOT_PATTERNS: list[re.Pattern] = [
    re.compile(r"(?:screenshot|screen\s*shot)", re.IGNORECASE),
    re.compile(r"(?:หน้าจอ|ภาพหน้าจอ)"),
]

# Scanned document indicators
SCAN_DOC_PATTERNS: list[re.Pattern] = [
    re.compile(r"(?:scan|doc|document|pdf)", re.IGNORECASE),
]

# All document indicator patterns combined
ALL_DOCUMENT_PATTERNS: list[re.Pattern] = (
    BANK_SLIP_PATTERNS + SCREENSHOT_PATTERNS + SCAN_DOC_PATTERNS
)

# Recognized image extensions
IMAGE_EXTENSIONS: set[str] = {
    ".jpg", ".jpeg", ".png", ".heic", ".heif", ".tiff", ".tif",
    ".raw", ".cr2", ".nef", ".arw", ".dng",
}

def matches_document_pattern(filepath: str) -> bool:
    """Return True if the filepath or filename matches any document indicator pattern."""
    for pattern in ALL_DOCUMENT_PATTERNS:
        if pattern.search(filepath):
            return True
    return False

def is_image_extension(filepath: str) -> bool:
    """Return True if the file has a recognized image extension."""
    from pathlib import Path
    return Path(filepath).suffix.lower() in IMAGE_EXTENSIONS
```

### 4. File Classifier (`classifier.py`)

Classification logic implemented as Python functions with type hints. Imports patterns from the shared `patterns` module.

```python
from pathlib import Path
from enum import Enum
from patterns import matches_document_pattern, is_image_extension

class Classification(Enum):
    DOCUMENT = "document"
    PHOTO = "photo"

class Pass2Result(Enum):
    DOCUMENT = "document"
    PHOTO = "photo"
    UNCERTAIN = "uncertain"

def classify_pass1(filepath: Path) -> Classification | None:
    """Pattern matching on filename and path using shared patterns. Returns None if image needing Pass 2."""
    ...

def classify_pass2(filepath: Path) -> Pass2Result:
    """OCR analysis using pytesseract. Returns classification or UNCERTAIN for Pass 3."""
    ...

def classify_pass3(filepath: Path, gemini_client) -> Classification:
    """Gemini Flash API vision classification. Defaults to PHOTO on failure."""
    ...

def classify_file(filepath: Path, gemini_client) -> Classification:
    """Full three-pass classification pipeline."""
    ...
```

- **Pass 1** (`classify_pass1`): Uses `matches_document_pattern()` and `is_image_extension()` from `patterns.py`. Case-insensitive regex against known document indicators including Thai keywords (สลิป, โอนเงิน, ใบเสร็จ, ธนาคาร, หน้าจอ, ภาพหน้าจอ). Non-image extensions → `DOCUMENT`. Image extensions → `None` (advance to Pass 2).
- **Pass 2** (`classify_pass2`): Downloads file to `/tmp/ocr_work/`, runs `pytesseract.image_to_string()` with `config='--oem 0 -l eng'` on a `Pillow` Image, counts characters. ≥50 → `DOCUMENT`, <10 → `PHOTO`, 10-49 → `UNCERTAIN` (advance to Pass 3). Cleans up temp file after.
- **Pass 3** (`classify_pass3`): Sends image to Gemini Flash API via `google-generativeai` SDK with classification prompt. Rate-limited using `time.sleep()`. Returns API response or defaults to `PHOTO` on failure.

### 5. Pre-Scan Script (`prescan.py`)

A standalone script that runs locally (no EC2 required) to estimate file classification before running the full migration. Uses only Python standard library — imports patterns from the shared `patterns` module.

```python
import json
import sys
from pathlib import Path
from patterns import matches_document_pattern, is_image_extension

@dataclass
class PreScanSummary:
    documents: list[str]       # files matching document patterns
    potential_photos: list[str] # image files not matching patterns
    others: list[str]          # non-image files not matching patterns
    total: int = 0

def load_file_list(json_path: str) -> list[dict]:
    """Load rclone lsjson output from onedrive_files.json."""
    with open(json_path, "r", encoding="utf-8") as f:
        return json.load(f)

def categorize_file(entry: dict) -> str:
    """Categorize a single file entry into 'document', 'potential_photo', or 'other'.
    Uses the same shared patterns as classifier.py Pass 1."""
    filepath = entry.get("Path", "")
    if matches_document_pattern(filepath):
        return "document"
    if is_image_extension(filepath):
        return "potential_photo"
    return "other"

def run_prescan(json_path: str, save_photos: bool = False) -> PreScanSummary:
    """Run pre-scan and return summary. Optionally saves potential_photos.txt."""
    ...

def print_summary(summary: PreScanSummary) -> None:
    """Print counts and percentages for each category."""
    ...
```

Usage:
```bash
# Generate file listing locally
rclone lsjson --recursive onedrive: > onedrive_files.json

# Run pre-scan
python prescan.py onedrive_files.json
python prescan.py onedrive_files.json --save-photos  # also saves potential_photos.txt
```

### 6. Album Organizer (`album_organizer.py`)

Determines the target Google Photos album for each photo:

```python
from pathlib import Path
from datetime import datetime
import exifread
from PIL import Image

def get_photo_date(filepath: Path) -> str:
    """Extract date from EXIF metadata or fall back to file mtime. Returns 'YYYY-MM'."""
    ...

def get_album_path(date_str: str) -> str:
    """Convert 'YYYY-MM' to Google Photos album path."""
    ...
```

- Extracts EXIF `DateTimeOriginal` using `exifread` or `Pillow`'s EXIF interface
- Falls back to file modification date (`Path.stat().st_mtime`) if no EXIF data
- Returns album name format: `"2023-01"`, `"2023-02"`, etc.

### 7. Summary Reporter (`summary_reporter.py`)

Tracks counters throughout migration using Python dataclasses and outputs final report:

```python
from dataclasses import dataclass, field

@dataclass
class MigrationSummary:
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
        """Output formatted migration summary to stdout and log file."""
        ...
```

## Data Models

### Rclone Remote Configurations (Headless via Environment Variables)

Rclone remotes are configured entirely via environment variables using the `RCLONE_CONFIG_<REMOTE>_<KEY>` pattern. No `rclone.conf` file is needed on the EC2 instance.

Prerequisite — user runs locally:
```bash
rclone authorize "onedrive"    # → copies JSON token
rclone authorize "drive"       # → copies JSON token
rclone authorize "google photos" # → copies JSON token
```

Environment variables set on EC2 (via Terraform/user data):
```bash
# OneDrive
RCLONE_CONFIG_ONEDRIVE_TYPE=onedrive
RCLONE_CONFIG_ONEDRIVE_TOKEN='{"access_token":"...","refresh_token":"...","expiry":"..."}'

# Google Drive
RCLONE_CONFIG_GDRIVE_TYPE=drive
RCLONE_CONFIG_GDRIVE_SCOPE=drive
RCLONE_CONFIG_GDRIVE_TOKEN='{"access_token":"...","refresh_token":"...","expiry":"..."}'

# Google Photos
RCLONE_CONFIG_GPHOTOS_TYPE=google photos
RCLONE_CONFIG_GPHOTOS_TOKEN='{"access_token":"...","refresh_token":"...","expiry":"..."}'

# Gemini API
GEMINI_API_KEY=your-gemini-api-key
```

### File Classification Record

During migration, each file is tracked using a Python dataclass:

```python
from dataclasses import dataclass
from pathlib import Path

@dataclass
class FileRecord:
    onedrive_path: str
    classification: str          # "document" or "photo"
    classified_by_pass: str      # "pass1", "pass2", or "pass3"
    ocr_char_count: int | None   # None if not OCR'd
    destination_path: str        # e.g. "gphotos:album/2023-01/IMG_001.jpg"
```

Classification records are serialized to a JSON Lines (`.jsonl`) log file for resumability and debugging:

```json
{"onedrive_path": "Photos/2023/IMG_001.jpg", "classification": "photo", "classified_by_pass": "pass1", "ocr_char_count": null, "destination_path": "gphotos:album/2023-01/IMG_001.jpg"}
{"onedrive_path": "Documents/bank_slip.png", "classification": "document", "classified_by_pass": "pass1", "ocr_char_count": null, "destination_path": "gdrive:Documents/bank_slip.png"}
{"onedrive_path": "Photos/2023/IMG_002.jpg", "classification": "document", "classified_by_pass": "pass2", "ocr_char_count": 87, "destination_path": "gdrive:Photos/2023/IMG_002.jpg"}
{"onedrive_path": "Photos/2023/IMG_003.jpg", "classification": "photo", "classified_by_pass": "pass3", "ocr_char_count": 23, "destination_path": "gphotos:album/2023-06/IMG_003.jpg"}
```

### Migration Summary Structure

```python
@dataclass
class MigrationSummary:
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
```

### Terraform Variables

```hcl
variable "aws_region" {
  default = "us-east-1"
}

variable "instance_type" {
  default = "t4g.small"
}

variable "volume_size" {
  default = 30
}

variable "project_name" {
  default = "ec2-rclone-migration"
}

variable "ssh_public_key_path" {
  default = "key/ec2-rclone.pem"
}

variable "onedrive_token" {
  description = "OAuth2 JSON token for OneDrive (from rclone authorize)"
  type        = string
  sensitive   = true
}

variable "gdrive_token" {
  description = "OAuth2 JSON token for Google Drive (from rclone authorize)"
  type        = string
  sensitive   = true
}

variable "gphotos_token" {
  description = "OAuth2 JSON token for Google Photos (from rclone authorize)"
  type        = string
  sensitive   = true
}

variable "gemini_api_key" {
  description = "Gemini Flash API key for Pass 3 classification"
  type        = string
  sensitive   = true
}
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

Note: Requirements 1, 2, 3, 8, 9, and 11 are infrastructure/integration concerns (Terraform IaC, rclone remote setup, SSH connectivity, cleanup) and are not suitable for property-based testing. They are covered by smoke tests and integration tests in the Testing Strategy section. The properties below focus on the file classification logic (Requirement 4), path mapping (Requirements 5, 6), summary reporting (Requirement 7), and pre-scan estimation (Requirement 10).

### Property 1: Classifier completeness

*For any* file with a valid path and extension, the File Classifier SHALL return exactly one of `Classification.DOCUMENT` or `Classification.PHOTO` — never an error, empty result, or other value.

**Validates: Requirements 4.1**

### Property 2: Pass 1 document pattern recognition

*For any* filename or directory path containing document indicator patterns (bank/slip/receipt/payment/transfer, k-plus/scb/kbank, สลิป/โอนเงิน/ใบเสร็จ/ธนาคาร, screenshot/screen shot/หน้าจอ/ภาพหน้าจอ, scan/doc/document/pdf — case-insensitive for English patterns), Pass 1 SHALL classify the file as "document" regardless of file extension.

**Validates: Requirements 4.2, 4.3, 4.4**

### Property 3: Pass 1 image routing to Pass 2

*For any* file with an image extension (JPEG, PNG, HEIC, HEIF, TIFF, RAW) whose filename and path do not match any document indicator pattern, Pass 1 SHALL return `None` (advancing to Pass 2).

**Validates: Requirements 4.5**

### Property 4: Pass 1 non-image format handling

*For any* file whose extension is not a recognized image format and whose filename does not match document indicator patterns, Pass 1 SHALL classify the file as "document".

**Validates: Requirements 4.6**

### Property 5: Pass 2 OCR threshold classification

*For any* OCR character count `n`:

- If `n >= 50`, Pass 2 SHALL return `Pass2Result.DOCUMENT`
- If `n < 10`, Pass 2 SHALL return `Pass2Result.PHOTO`
- If `10 <= n <= 49`, Pass 2 SHALL return `Pass2Result.UNCERTAIN` (advancing to Pass 3)

The three ranges are exhaustive and mutually exclusive for all non-negative integers.

**Validates: Requirements 4.8, 4.9, 4.10**

### Property 6: Directory structure preservation

*For any* OneDrive source path, the corresponding Google Drive destination path SHALL preserve the identical directory structure (same directory nesting and filenames).

**Validates: Requirements 5.2**

### Property 7: Album name from date

*For any* valid date (from EXIF metadata or file modification date), the album name SHALL be formatted as "YYYY-MM" matching the year and month of that date.

**Validates: Requirements 6.2, 6.3, 6.4**

### Property 8: Summary counter conservation

*For any* set of migration results, the following invariants SHALL hold:

- `total_files == pass1_documents + files_advanced_to_pass2`
- `files_advanced_to_pass2 == pass2_reclassified + pass2_confirmed_photos + files_advanced_to_pass3`
- `total_files == gdrive_success + gphotos_success + len(transfer_failures)`

**Validates: Requirements 7.1, 7.2, 7.3**

### Property 9: Pre-scan and Pass 1 classification equivalence

*For any* file entry from an rclone lsjson listing, the pre-scan classification using filename patterns SHALL produce an identical result to Pass 1 of the File Classifier for the same input — specifically, if Pass 1 classifies a file as "document", the pre-scan SHALL categorize it as "Documents", and if Pass 1 returns `None` (image needing Pass 2), the pre-scan SHALL categorize it as "Potential Photos" (for image extensions) or "Others" (for non-image extensions).

**Validates: Requirements 10.2**

### Property 10: Pre-scan categorization exhaustiveness

*For any* set of file entries, every file SHALL be categorized into exactly one of the three groups (Documents, Potential Photos, Others), and the sum of all three group counts SHALL equal the total number of input files.

**Validates: Requirements 10.3, 10.4**

### Property 11: Pre-scan summary percentage conservation

*For any* set of file entries, the percentages reported for Documents, Potential Photos, and Others SHALL sum to 100% (within floating-point tolerance), and each percentage SHALL equal its group count divided by total files times 100.

**Validates: Requirements 10.4**

## Error Handling

| Scenario | Behavior | Requirement |
| --- | --- | --- |
| Gemini API key missing/empty | Migration script exits with `SystemExit` before starting | 2.5, 2.6 |
| `RCLONE_CONFIG_*` env vars missing | Migration script exits with `SystemExit` listing missing variables | 3.2 |
| OCR engine fails on a file | File advances to Pass 3; OCR failure logged via `logging.warning()` | 4.13 |
| Gemini API call fails/times out | File defaults to `Classification.PHOTO`; failure logged via `logging.warning()` | 4.17 |
| Gemini API rate limit hit | Exponential backoff with retry using `time.sleep()`; respects quota | 4.18 |
| File transfer to Google Drive fails | rclone retries up to 3 times (`--retries 3`); failure logged with path | 5.4 |
| File transfer to Google Photos fails | rclone retries up to 3 times (`--retries 3`); failure logged with path | 6.6 |
| EXIF metadata missing from photo | Falls back to `Path.stat().st_mtime` for album placement | 6.4 |
| Temp storage fills during OCR batch | Controlled batch size (50-100 files) prevents exceeding 30GB EBS; temp copies deleted immediately after each batch | 4.11, 4.12 |
| Terraform provisioning fails | Standard terraform error output; no partial cleanup needed (terraform manages state) | 1.x |
| SSH connection fails | User retries manually; terraform outputs correct command | 8.1, 8.2 |

## Testing Strategy

### Infrastructure Tests (Terraform)

Since Requirements 1, 8, and 9 are IaC, use `terraform plan` validation and smoke tests:

- Validate `terraform plan` output contains correct resource configurations (AMI, instance type, volume size, security group rules, tags)
- After `terraform apply`, smoke test: SSH into instance, verify `rclone --version`, `tesseract --version`, and `python3 --version` succeed
- Verify pip packages installed: `python3 -c "import pytesseract; import PIL; import google.generativeai; import exifread"`
- After migration, verify `terraform destroy` removes all resources

### Unit Tests (`pytest`)

Example-based tests using `pytest`:

- `classify_pass1` with known filenames: `"bank_slip_2023.png"` → `Classification.DOCUMENT`, `"IMG_20230101.jpg"` → `None`
- `classify_pass1` with edge cases: mixed case `"BaNk_SLiP.jpg"`, path-based matching `"/receipts/photo.jpg"`
- `classify_pass1` with Thai keywords: `"สลิป_2023.png"` → `Classification.DOCUMENT`, `"โอนเงิน_receipt.jpg"` → `Classification.DOCUMENT`, `"ภาพหน้าจอ_01.png"` → `Classification.DOCUMENT`
- `patterns.matches_document_pattern` with Thai and English mixed filenames
- `prescan.categorize_file` with sample rclone lsjson entries: image files, document-pattern files, non-image files
- `prescan.load_file_list` with valid and malformed JSON input
- `prescan.print_summary` output format: verify counts and percentages are present
- `classify_pass2_threshold` with boundary values: 0, 9, 10, 49, 50, 100 characters
- Gemini API key validation: empty string, `None`, missing env var
- `get_photo_date` with known EXIF data → expected `"YYYY-MM"` strings
- `get_photo_date` fallback to mtime when EXIF is absent
- `MigrationSummary.print_report()` output format: verify all required fields present
- `FileRecord` serialization to/from JSON Lines

### Property-Based Tests (`hypothesis`)

Using the `hypothesis` library for Python property-based testing:

- **Library**: `hypothesis` (Python PBT library)
- **Minimum iterations**: 100 per property (configured via `@settings(max_examples=100)`)
- **Test framework**: `pytest` with `hypothesis` plugin
- **Tag format**: `Feature: ec2-rclone-migration, Property {N}: {title}`

Each correctness property (1–11) maps to a single property-based test:

1. **Property 1 test**: Generate random file paths with random extensions using `st.text()` and `st.sampled_from()` → verify `classify_file()` returns `Classification.DOCUMENT` or `Classification.PHOTO`
2. **Property 2 test**: Generate random filenames containing at least one document indicator pattern (English or Thai) → verify `classify_pass1()` returns `Classification.DOCUMENT`
3. **Property 3 test**: Generate random image filenames (with image extensions) without document patterns → verify `classify_pass1()` returns `None`
4. **Property 4 test**: Generate random filenames with non-image extensions and no document patterns → verify `classify_pass1()` returns `Classification.DOCUMENT`
5. **Property 5 test**: Generate random non-negative integers via `st.integers(min_value=0)` → verify threshold function returns correct `Pass2Result` for each range
6. **Property 6 test**: Generate random directory paths via `st.text()` → verify source and destination paths match
7. **Property 7 test**: Generate random valid dates via `st.dates()` → verify album name matches `"YYYY-MM"` format of that date
8. **Property 8 test**: Generate random sets of per-pass counters via `st.integers(min_value=0)` → verify conservation invariants hold
9. **Property 9 test**: Generate random file entries (path + extension combinations) via `st.text()` and `st.sampled_from()` → run both `prescan.categorize_file()` and `classifier.classify_pass1()` on the same input → verify classification equivalence
10. **Property 10 test**: Generate random lists of file entries via `st.lists()` → run pre-scan categorization → verify every file is in exactly one group and group counts sum to total
11. **Property 11 test**: Generate random lists of file entries via `st.lists(min_size=1)` → run pre-scan summary → verify percentages sum to 100% (within tolerance) and each percentage matches count/total*100

### Integration Tests

- Rclone remote configuration: verify `rclone listremotes` shows all three remotes after setup
- End-to-end with small test dataset: 5–10 files of known types, verify correct routing
- Gemini API mock: use `unittest.mock.patch` to verify request format and response handling
- Transfer verification: compare source and destination file counts
- Pre-scan end-to-end: run `prescan.py` against a sample `onedrive_files.json` with known file entries, verify category counts match expected values
- Pre-scan file output: run with `--save-photos` flag, verify `potential_photos.txt` contains exactly the expected image file paths
