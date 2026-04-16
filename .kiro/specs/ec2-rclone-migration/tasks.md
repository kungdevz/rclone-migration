# Implementation Plan: EC2 Rclone Migration

## Overview

Implement the OneDrive-to-Google-Drive/Photos migration system: Terraform infrastructure, shared pattern module, three-pass file classifier, album organizer, pre-scan estimator, migration orchestrator, and summary reporter. Each task builds incrementally — patterns first, then classifier, then transfer logic, then wiring.

## Tasks

- [x] 1. Create Terraform infrastructure module
  - [x] 1.1 Create `terraform/variables.tf` with all input variables (aws_region, instance_type, volume_size, project_name, ssh_public_key_path, onedrive_token, gdrive_token, gphotos_token, gemini_api_key) with types, defaults, descriptions, and `sensitive = true` for tokens
    - _Requirements: 1.1, 1.2, 1.5, 1.7, 3.5_
  - [x] 1.2 Create `terraform/main.tf` with VPC, public subnet, internet gateway, route table, security group (SSH inbound, all outbound), key pair from `key/ec2-rclone.pem`, and EC2 instance (t4g.small, AL2023 ARM64 AMI, 30GB gp3 EBS with delete_on_termination)
    - User data script: install rclone ARM64 binary, tesseract + tesseract-langpack-eng, python3 + pip, pip install pytesseract Pillow pillow-heif google-generativeai exifread
    - User data script: export RCLONE_CONFIG_* env vars and GEMINI_API_KEY from Terraform variables
    - Tag all resources with `project = var.project_name`
    - _Requirements: 1.1, 1.2, 1.3, 1.5, 1.6, 1.7, 1.8, 2.1, 2.2, 2.3, 2.4, 2.7, 3.5, 10.2_
  - [x] 1.3 Create `terraform/outputs.tf` with `instance_public_ip` and `ssh_command` outputs
    - SSH command format: `ssh -i key/ec2-rclone.pem ec2-user@<ip>`
    - _Requirements: 1.4, 8.1, 8.3_

- [x] 2. Implement shared pattern module and classifier
  - [x] 2.1 Create `scripts/patterns.py` with centralized regex patterns (bank slip EN+TH, screenshot EN+TH, scan/doc patterns), IMAGE_EXTENSIONS set, `matches_document_pattern()` and `is_image_extension()` functions
    - _Requirements: 4.2, 4.3, 4.4, 4.5, 4.6, 9.2_
  - [x] 2.2 Create `scripts/classifier.py` with `Classification` enum, `Pass2Result` enum, `FileRecord` dataclass, and three-pass classification functions
    - `classify_pass1`: pattern matching via `patterns.py`, returns `Classification.DOCUMENT` or `None` (advance to Pass 2)
    - `classify_pass2`: pytesseract OCR with `--oem 0 -l eng`, threshold logic (≥50 → DOCUMENT, <10 → PHOTO, 10-49 → UNCERTAIN), temp file cleanup
    - `classify_pass3`: Gemini Flash API call with rate limiting, defaults to PHOTO on failure
    - `classify_file`: full pipeline orchestrating all three passes
    - Batch processing support (50-100 files) with temp file cleanup after each batch
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10, 4.11, 4.12, 4.13, 4.14, 4.15, 4.16, 4.17, 4.18_
  - [ ] 2.3 Write property test for classifier completeness
    - **Property 1: Classifier completeness**
    - **Validates: Requirements 4.1**
  - [ ] 2.4 Write property test for Pass 1 document pattern recognition
    - **Property 2: Pass 1 document pattern recognition**
    - **Validates: Requirements 4.2, 4.3, 4.4**
  - [ ] 2.5 Write property test for Pass 1 image routing to Pass 2
    - **Property 3: Pass 1 image routing to Pass 2**
    - **Validates: Requirements 4.5**
  - [ ] 2.6 Write property test for Pass 1 non-image format handling
    - **Property 4: Pass 1 non-image format handling**
    - **Validates: Requirements 4.6**
  - [ ] 2.7 Write property test for Pass 2 OCR threshold classification
    - **Property 5: Pass 2 OCR threshold classification**
    - **Validates: Requirements 4.8, 4.9, 4.10**
  - [ ] 2.8 Write unit tests for classifier (known filenames, Thai keywords, edge cases, boundary values)
    - Test `classify_pass1` with bank slips, screenshots, Thai keywords, mixed case, path-based matching
    - Test OCR threshold boundaries: 0, 9, 10, 49, 50, 100 characters
    - Test Gemini API key validation
    - _Requirements: 4.2, 4.3, 4.4, 4.8, 4.9, 4.10, 2.5, 2.6_

- [x] 3. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Implement album organizer and summary reporter
  - [x] 4.1 Create `scripts/album_organizer.py` with `get_photo_date()` (EXIF extraction via exifread/Pillow, fallback to file mtime) and `get_album_path()` returning "YYYY-MM" format
    - _Requirements: 6.2, 6.3, 6.4_
  - [ ] 4.2 Write property test for album name from date
    - **Property 7: Album name from date**
    - **Validates: Requirements 6.2, 6.3, 6.4**
  - [ ] 4.3 Write unit tests for album organizer (known EXIF dates, mtime fallback)
    - _Requirements: 6.2, 6.3, 6.4_
  - [x] 4.4 Create `scripts/summary_reporter.py` with `MigrationSummary` dataclass and `print_report()` method
    - Track per-pass classification counts, transfer successes/failures, OCR failures, Gemini failures, API call count, estimated cost
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7_
  - [ ] 4.5 Write property test for summary counter conservation
    - **Property 8: Summary counter conservation**
    - **Validates: Requirements 7.1, 7.2, 7.3**
  - [ ] 4.6 Write property test for directory structure preservation
    - **Property 6: Directory structure preservation**
    - **Validates: Requirements 5.2**
  - [ ] 4.7 Write unit tests for summary reporter (print_report output format, all fields present)
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7_

- [x] 5. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Implement pre-scan estimation script
  - [x] 6.1 Create `scripts/prescan.py` with `PreScanSummary` dataclass, `load_file_list()`, `categorize_file()` (using shared `patterns.py`), `run_prescan()`, `print_summary()`, and argparse CLI with `--save-photos` flag
    - Uses only Python standard library + shared patterns module
    - Outputs counts and percentages for Documents, Potential Photos, Others
    - Optionally saves `potential_photos.txt`
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6_
  - [ ] 6.2 Write property test for pre-scan and Pass 1 classification equivalence
    - **Property 9: Pre-scan and Pass 1 classification equivalence**
    - **Validates: Requirements 10.2**
  - [ ] 6.3 Write property test for pre-scan categorization exhaustiveness
    - **Property 10: Pre-scan categorization exhaustiveness**
    - **Validates: Requirements 10.3, 10.4**
  - [ ] 6.4 Write property test for pre-scan summary percentage conservation
    - **Property 11: Pre-scan summary percentage conservation**
    - **Validates: Requirements 10.4**
  - [ ] 6.5 Write unit tests for pre-scan (sample lsjson entries, load_file_list, print_summary format)
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5_

- [x] 7. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. Implement migration orchestrator and wire everything together
  - [x] 8.1 Create `scripts/requirements.txt` with Python dependencies (pytesseract, Pillow, pillow-heif, google-generativeai, exifread)
    - _Requirements: 2.7_
  - [x] 8.2 Create `scripts/migrate.py` with argparse CLI, logging setup, and migration phases
    - **Setup phase**: validate RCLONE_CONFIG_* env vars (ONEDRIVE_TYPE, ONEDRIVE_TOKEN, GDRIVE_TYPE, GDRIVE_TOKEN, GPHOTOS_TYPE, GPHOTOS_TOKEN) and GEMINI_API_KEY; exit with clear error if missing
    - **Scan phase**: run `rclone lsjson --recursive onedrive:` via subprocess, parse JSON output
    - **Classify phase**: run three-pass classifier on each file in batches (50-100), track FileRecords, write JSONL log
    - **Transfer phase**: copy documents to Google Drive preserving directory structure (`rclone copyto` with `--retries 3`), upload photos to Google Photos by album (`rclone copyto` to `gphotos:album/YYYY-MM/`), display progress
    - **Report phase**: output MigrationSummary via summary_reporter
    - _Requirements: 2.5, 2.6, 3.1, 3.2, 4.1, 4.7, 4.11, 4.12, 5.1, 5.2, 5.3, 5.4, 6.1, 6.2, 6.5, 6.6, 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7_
  - [ ] 8.3 Write integration tests for migrate.py
    - Mock rclone subprocess calls and Gemini API
    - Test env var validation (missing vars, empty tokens)
    - Test end-to-end flow with small mock dataset (5-10 files)
    - _Requirements: 3.1, 3.2, 5.1, 5.2, 6.1, 6.2_

- [x] 9. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties from the design document
- Unit tests validate specific examples and edge cases
- Terraform module is created first since it defines the deployment target
- `patterns.py` is implemented before both `classifier.py` and `prescan.py` to ensure shared pattern consistency (Property 9)
- All rclone interactions use `subprocess.run()` — no rclone Python bindings
