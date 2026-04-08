# Requirements Document

## Introduction

This feature provisions an AWS EC2 instance using Terraform, installs and configures rclone, Tesseract OCR (lightweight mode), Python 3 with classification libraries (`pytesseract`, `google-generativeai`, `Pillow`, `pillow-heif`, `exifread`), and Gemini Flash API access on it, and migrates approximately 950 GB of files from Microsoft OneDrive to Google Drive and Google Photos. The EC2 instance uses a Graviton-based t4g.small instance type (ARM64 architecture) for approximately 20% cost savings over equivalent x86 instances. Files are categorized during migration using a three-pass approach designed to minimize Gemini API costs: Pass 1 classifies by filename patterns (free), Pass 2 runs Tesseract OCR in lightweight legacy engine mode on remaining images (free), and Pass 3 uses Gemini Flash API only for images where OCR results are uncertain (paid, minimal usage). Documents are sent to Google Drive, while actual photos are uploaded to Google Photos and organized into albums by year and month. The EC2 instance uses streaming via rclone with temporary local storage for OCR and Gemini processing. An existing SSH key (`key/ec2-rclone.pem`) is used for instance access.

## Glossary

- **Terraform_Module**: The set of Terraform configuration files (`.tf`) that define and provision the AWS EC2 instance and its associated resources (VPC, security group, etc.)
- **EC2_Instance**: The AWS EC2 virtual machine (Graviton-based t4g.small, ARM64 architecture) provisioned by the Terraform_Module to run the rclone migration
- **Rclone**: The open-source command-line tool installed on the EC2_Instance to sync files between cloud storage providers
- **OneDrive_Remote**: The rclone remote configuration representing the source Microsoft OneDrive account
- **GoogleDrive_Remote**: The rclone remote configuration representing the destination Google Drive account for non-photo files (bank slips, screenshots, documents)
- **GooglePhotos_Remote**: The rclone remote configuration representing the destination Google Photos account for actual photos
- **File_Classifier**: The logic within the Migration_Script that categorizes files from OneDrive into two groups: non-photo files (bank slips, screenshots, documents) and actual photos, using a three-pass approach: Pass 1 (filename pattern matching, free), Pass 2 (Tesseract OCR analysis, free), and Pass 3 (Gemini Flash API vision analysis, paid) only when OCR results are uncertain
- **OCR_Engine**: The Tesseract OCR tool installed on the EC2_Instance in lightweight configuration (legacy engine mode `--oem 0`, English language only, minimal dependencies), used by the File_Classifier in Pass 2 to analyze image content and detect text in files that passed Pass 1 as "photo"
- **OCR_Text_Threshold**: The minimum character count (50 characters) above which an image is definitively reclassified from "photo" to "document" by the OCR_Engine in Pass 2
- **OCR_Uncertainty_Range**: The character count range (10 to 50 characters) in which the OCR_Engine result is considered uncertain — too little text to confidently classify as "document", but enough text detected to warrant further analysis by the Gemini_API in Pass 3
- **Gemini_API**: The Google Gemini Flash API (cheapest model tier) used by the File_Classifier in Pass 3 to perform vision-based classification on images where the OCR_Engine result falls within the OCR_Uncertainty_Range. Requires a Gemini API key configured on the EC2_Instance
- **SSH_Key**: The existing RSA private key located at `key/ec2-rclone.pem` used to authenticate SSH connections to the EC2_Instance
- **Migration_Script**: The Python application (`migrate.py`) that orchestrates the file classification (using `pytesseract`, `google-generativeai`, `Pillow`, `pillow-heif`, `exifread`) and rclone copy operations (via `subprocess`) from OneDrive_Remote to GoogleDrive_Remote and GooglePhotos_Remote

## Requirements

### Requirement 1: EC2 Instance Provisioning

**User Story:** As a user, I want to provision an EC2 instance on AWS using Terraform, so that I have a dedicated machine to run the photo migration.

#### Acceptance Criteria

1. THE Terraform_Module SHALL define an EC2_Instance resource using an Amazon Linux 2023 ARM64 AMI (compatible with Graviton processors)
2. THE Terraform_Module SHALL configure the EC2_Instance to use the SSH_Key at `key/ec2-rclone.pem` for SSH access
3. THE Terraform_Module SHALL create a security group that allows inbound SSH traffic on port 22 and all outbound traffic
4. THE Terraform_Module SHALL output the public IP address of the EC2_Instance after provisioning
5. THE Terraform_Module SHALL use a `t4g.small` Graviton-based instance type (ARM64 architecture) for the EC2_Instance to provide cost-efficient OCR processing workloads at approximately 20% lower cost than equivalent x86 instances
6. THE Terraform_Module SHALL create a VPC with a public subnet and internet gateway for the EC2_Instance
7. THE Terraform_Module SHALL attach a 30 GB gp3 EBS volume to the EC2_Instance for temporary working storage during OCR processing and rclone streaming operations against the 950 GB OneDrive source
8. THE Terraform_Module SHALL configure the EBS volume to be deleted on instance termination to avoid orphaned storage costs

### Requirement 2: Rclone Installation

**User Story:** As a user, I want rclone installed on the EC2 instance automatically, so that I do not have to manually set it up.

#### Acceptance Criteria

1. WHEN the EC2_Instance is provisioned, THE Terraform_Module SHALL install Rclone on the EC2_Instance via a user data script
2. WHEN the installation completes, THE EC2_Instance SHALL have the `rclone` command available in the system PATH
3. WHEN the EC2_Instance is provisioned, THE Terraform_Module SHALL install Tesseract OCR with English language data only (no additional training data or language packs) on the EC2_Instance via the user data script
4. WHEN the installation completes, THE EC2_Instance SHALL have the `tesseract` command available in the system PATH configured to use the legacy engine mode (`--oem 0`) and English language (`-l eng`) as defaults
5. WHEN the EC2_Instance is provisioned, THE Migration_Script SHALL require a Gemini API key to be provided for Gemini_API access used in Pass 3 of the File_Classifier
6. THE Migration_Script SHALL validate that the Gemini API key is configured before starting the migration process
7. THE Python environment SHALL include HEIC/HEIF decoding libraries (e.g., `pillow-heif` or `pyheif`) to ensure the File_Classifier can decode HEIC/HEIF image formats for OCR and Gemini processing

### Requirement 3: Rclone Remote Configuration

**User Story:** As a user, I want rclone configured with OneDrive, Google Drive, and Google Photos remotes using headless authentication, so that the migration can start automatically without interactive OAuth2 setup on the EC2 instance.

#### Acceptance Criteria

1. THE Migration_Script SHALL authenticate rclone remotes using `RCLONE_CONFIG_<REMOTE>_<KEY>` environment variables for headless configuration (e.g., `RCLONE_CONFIG_ONEDRIVE_TOKEN`, `RCLONE_CONFIG_GDRIVE_TOKEN`, `RCLONE_CONFIG_GPHOTOS_TOKEN`)
2. THE Migration_Script SHALL validate that all required `RCLONE_CONFIG_*` environment variables are present before starting the migration
3. AS a prerequisite, THE user SHALL run `rclone authorize` on their local machine for each remote (OneDrive, Google Drive, Google Photos) to generate OAuth2 JSON tokens
4. THE user SHALL provide the generated OAuth2 JSON tokens to the EC2_Instance via a `.env` file or Terraform variables
5. THE Terraform_Module SHALL pass the OAuth2 tokens to the EC2_Instance as environment variables via user data or instance metadata
6. WHEN the `RCLONE_CONFIG_*` environment variables are set, THE Rclone SHALL use them directly for authentication without requiring `rclone config` to be run on the EC2_Instance

### Requirement 4: File Classification

**User Story:** As a user, I want the migration script to automatically classify my OneDrive files into photos and non-photo documents using a three-pass approach that minimizes Gemini API costs, so that each type is routed to the correct destination.

#### Acceptance Criteria

**Pass 1 — Filename Pattern Matching (Free)**

1. WHEN the Migration_Script scans files from the OneDrive_Remote, THE File_Classifier SHALL categorize each file as either a "photo" or a "document" using a three-pass approach: Pass 1 (filename pattern matching), Pass 2 (Tesseract OCR), and Pass 3 (Gemini Flash API for uncertain cases)
2. THE File_Classifier SHALL classify files containing bank slip indicators (e.g., filenames or directory paths containing "bank", "slip", "transfer", "receipt", "payment", "k-plus", "scb", "kbank", "สลิป", "โอนเงิน", "ใบเสร็จ", "ธนาคาร") as "document" during Pass 1 without further processing
3. THE File_Classifier SHALL classify files identified as screenshots (e.g., filenames containing "screenshot", "screen shot", "Screen Shot", "หน้าจอ", "ภาพหน้าจอ", or matching screenshot naming patterns from devices) as "document" during Pass 1 without further processing
4. THE File_Classifier SHALL classify files identified as scanned documents (e.g., filenames containing "scan", "doc", "document", "pdf") as "document" during Pass 1 without further processing
5. THE File_Classifier SHALL classify all remaining image files (JPEG, PNG, HEIC, HEIF, TIFF, RAW formats) as "photo" after Pass 1, advancing them to Pass 2
6. IF a file does not match any known image format, THEN THE File_Classifier SHALL classify the file as "document" during Pass 1 without further processing

**Pass 2 — Tesseract OCR Analysis (Free)**

7. WHEN an image file is classified as "photo" by Pass 1, THE File_Classifier SHALL download the file to temporary local storage and run the OCR_Engine in lightweight mode (`--oem 0 -l eng`) on the image as Pass 2
8. WHEN the OCR_Engine detects text content exceeding the OCR_Text_Threshold (50 or more characters), THE File_Classifier SHALL reclassify the file from "photo" to "document" without further processing
9. WHEN the OCR_Engine detects fewer than 10 characters of text, THE File_Classifier SHALL retain the "photo" classification without further processing
10. WHEN the OCR_Engine detects text content within the OCR_Uncertainty_Range (10 to 49 characters), THE File_Classifier SHALL advance the file to Pass 3 for Gemini_API analysis
11. WHEN Pass 2 completes for a file (regardless of outcome), THE Migration_Script SHALL delete the temporary local copy of the file to free working storage
12. THE File_Classifier SHALL process files in controlled batches of 50 to 100 files to ensure that the 30 GB EBS volume is never overwhelmed; temporary local copies MUST be deleted immediately after each batch is classified or transferred
13. IF the OCR_Engine fails to process an image file, THEN THE File_Classifier SHALL advance the file to Pass 3 for Gemini_API analysis and log the OCR failure

**Pass 3 — Gemini Flash API Vision Analysis (Paid, Minimal)**

14. WHEN a file is advanced to Pass 3, THE File_Classifier SHALL send the image to the Gemini_API with a prompt requesting classification as either "photo" or "document"
15. THE File_Classifier SHALL use the Gemini Flash model (cheapest available tier) for all Pass 3 API calls to minimize cost
16. WHEN the Gemini_API responds with a classification, THE File_Classifier SHALL apply the returned classification ("photo" or "document") as the final result
17. IF the Gemini_API call fails or times out, THEN THE File_Classifier SHALL default to the "photo" classification for that file and log the Gemini_API failure
18. THE File_Classifier SHALL include rate limiting for Gemini_API calls to stay within API quota limits

### Requirement 5: Document Migration to Google Drive

**User Story:** As a user, I want bank slips, screenshots, and documents to be migrated to Google Drive, so that non-photo files are stored separately from my photo library.

#### Acceptance Criteria

1. WHEN the File_Classifier categorizes a file as "document", THE Migration_Script SHALL copy the file from the OneDrive_Remote to the GoogleDrive_Remote
2. THE Migration_Script SHALL preserve the original directory structure from OneDrive when copying document files to the GoogleDrive_Remote
3. WHILE the document migration is in progress, THE Migration_Script SHALL display transfer progress including file count and transfer speed
4. IF a document file transfer fails, THEN THE Rclone SHALL retry the transfer up to 3 times before logging the failure

### Requirement 6: Photo Migration to Google Photos by Album

**User Story:** As a user, I want actual photos to be uploaded to Google Photos and organized into albums by year and month, so that my photo library is well-organized and browsable.

#### Acceptance Criteria

1. WHEN the File_Classifier categorizes a file as "photo", THE Migration_Script SHALL upload the file from the OneDrive_Remote to the GooglePhotos_Remote
2. THE Migration_Script SHALL organize uploaded photos into Google Photos albums named by year and month (e.g., "2023-01", "2023-02")
3. THE Migration_Script SHALL determine the photo date from EXIF metadata when available
4. IF a photo file lacks EXIF date metadata, THEN THE Migration_Script SHALL use the file modification date to determine the year and month for album placement
5. WHILE the photo migration is in progress, THE Migration_Script SHALL display transfer progress including file count and transfer speed
6. IF a photo file transfer fails, THEN THE Rclone SHALL retry the transfer up to 3 times before logging the failure

### Requirement 7: Migration Summary

**User Story:** As a user, I want a summary report after migration completes, so that I can verify all files were transferred correctly.

#### Acceptance Criteria

1. WHEN the migration completes, THE Migration_Script SHALL output a summary including total files processed, total files classified as "document", and total files classified as "photo"
2. WHEN the migration completes, THE Migration_Script SHALL report classification statistics per pass: files classified as "document" by Pass 1 (filename patterns), files reclassified from "photo" to "document" by Pass 2 (Tesseract OCR), files classified by Pass 3 (Gemini Flash API), and files that remained as "photo" without needing Pass 3
3. WHEN the migration completes, THE Migration_Script SHALL report the count of files successfully transferred to GoogleDrive_Remote and GooglePhotos_Remote separately
4. WHEN the migration completes, THE Migration_Script SHALL report the number of Gemini_API calls made and the estimated API cost based on Gemini Flash pricing
5. IF any file transfers failed, THEN THE Migration_Script SHALL list all failed file paths in the summary output
6. IF any OCR processing failures occurred, THEN THE Migration_Script SHALL report the count and paths of files where OCR analysis failed
7. IF any Gemini_API calls failed, THEN THE Migration_Script SHALL report the count and paths of files where Gemini_API classification failed

### Requirement 8: SSH Connectivity

**User Story:** As a user, I want to connect to the EC2 instance via SSH using my existing key, so that I can manage the migration process.

#### Acceptance Criteria

1. THE Terraform_Module SHALL output the SSH connection command using the SSH_Key at `key/ec2-rclone.pem`
2. WHEN the EC2_Instance is running, THE EC2_Instance SHALL accept SSH connections authenticated with the SSH_Key
3. THE Terraform_Module SHALL configure the EC2_Instance with a public IP address accessible over the internet

### Requirement 9: Pre-Scan Estimation

**User Story:** As a user, I want to run a pre-scan script locally against an rclone file listing to estimate how many files will be classified as documents versus photos, so that I can estimate Gemini API costs before running the full migration.

#### Acceptance Criteria

1. THE Pre_Scan_Script (`prescan.py`) SHALL load a file list from an `onedrive_files.json` file generated by `rclone lsjson --recursive`
2. THE Pre_Scan_Script SHALL use the same comprehensive regex patterns as the File_Classifier Pass 1, including both English keywords ("bank", "slip", "transfer", "receipt", "payment", "k-plus", "scb", "kbank", "screenshot", "screen shot", "scan", "doc", "document") and Thai keywords ("สลิป", "โอนเงิน", "ใบเสร็จ", "ธนาคาร", "หน้าจอ", "ภาพหน้าจอ")
3. THE Pre_Scan_Script SHALL categorize each file into one of three groups: "Documents" (matched regex pattern), "Potential Photos" (common image extensions but no regex match), and "Others" (non-image files with no regex match)
4. WHEN the pre-scan completes, THE Pre_Scan_Script SHALL output a summary report showing the count and total percentage for each category
5. THE Pre_Scan_Script SHALL optionally save the list of "Potential Photos" file paths to a separate text file (`potential_photos.txt`) for further Gemini API cost estimation
6. THE Pre_Scan_Script SHALL run locally (no EC2 required) using only Python standard library and the `onedrive_files.json` input file

### Requirement 10: Infrastructure Cleanup

**User Story:** As a user, I want to destroy all provisioned AWS resources after migration, so that I do not incur ongoing costs.

#### Acceptance Criteria

1. WHEN `terraform destroy` is executed, THE Terraform_Module SHALL remove the EC2_Instance and all associated resources (VPC, subnet, security group, internet gateway)
2. THE Terraform_Module SHALL tag all resources with a project identifier to enable easy identification and cleanup
