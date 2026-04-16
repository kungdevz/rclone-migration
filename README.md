# EC2 Rclone Migration

Migrate ~950 GB of files from Microsoft OneDrive to Google Drive and Google Photos using an AWS EC2 instance.

- Photos → Google Photos (organized by year/month albums)
- Documents, bank slips, screenshots → Google Drive (preserving directory structure)
- Three-pass classification: filename patterns → Tesseract OCR → Gemini Flash API

## Prerequisites

- [Terraform](https://developer.hashicorp.com/terraform/install) installed
- [rclone](https://rclone.org/install/) installed locally (for token generation)
- [Python 3.11+](https://www.python.org/) installed locally (for pre-scan)
- AWS account with credentials configured (`aws configure`)
- Google Cloud project with OAuth2 credentials (for Google Photos API)
- Gemini API key ([get one here](https://aistudio.google.com/app/apikey))

## Quick Start

### Step 1: Generate OAuth2 Tokens (Local)

Run these commands on your Mac. Each opens a browser for you to sign in and approve access.

```bash
# OneDrive
rclone authorize "onedrive"
# → Sign in to Microsoft → Approve → Copy the JSON token from terminal

# Google Drive
rclone authorize "drive"
# → Sign in to Google → Approve → Copy the JSON token from terminal

# Google Photos (requires OAuth2 client credentials)
rclone authorize "google photos" -- "YOUR_CLIENT_ID" "YOUR_CLIENT_SECRET"
# → Sign in to Google → Approve → Copy the JSON token from terminal
```

Each command prints a JSON token like:
```json
{"access_token":"ya29.xxx","token_type":"Bearer","refresh_token":"1//xxx","expiry":"2026-..."}
```

> **Google Photos note:** You need to create OAuth2 credentials in
> [Google Cloud Console](https://console.cloud.google.com/apis/credentials):
> 1. Create a project (or use existing)
> 2. Enable the "Photos Library API"
> 3. Create OAuth 2.0 Client ID (Desktop app)
> 4. Copy the Client ID and Client Secret

### Step 2: Configure Terraform Variables

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
```

Edit `terraform.tfvars` and paste your tokens:

```hcl
onedrive_token = '{"access_token":"...","refresh_token":"...","expiry":"..."}'
gdrive_token   = '{"access_token":"...","refresh_token":"...","expiry":"..."}'
gphotos_token  = '{"access_token":"...","refresh_token":"...","expiry":"..."}'
gemini_api_key = "your-gemini-api-key-here"
```

### Step 3: (Optional) Run Pre-Scan Estimation

Estimate how many files are documents vs photos before provisioning EC2:

```bash
# Generate file listing from OneDrive
rclone lsjson --recursive onedrive: > onedrive_files.json

# Run pre-scan
source .venv/bin/activate
python scripts/prescan.py onedrive_files.json

# Optionally save potential photos list for cost estimation
python scripts/prescan.py onedrive_files.json --save-photos
```

### Step 4: Provision EC2

```bash
cd terraform
terraform init
terraform plan
terraform apply
```

Terraform outputs the SSH command and public IP.

### Step 5: Run Migration

SSH into the instance and start the migration:

```bash
# SSH into EC2 (command from terraform output)
ssh -i key/ec2-rclone.pem ec2-user@<PUBLIC_IP>

# Run migration
python3 /home/ec2-user/scripts/migrate.py
```

The migration runs unattended. You can disconnect and reconnect later — use `screen` or `tmux` to keep it running:

```bash
# Start in a screen session
screen -S migration
python3 /home/ec2-user/scripts/migrate.py

# Detach: Ctrl+A, then D
# Reattach later: screen -r migration
```

### Step 6: Cleanup

After migration completes, destroy all AWS resources:

```bash
cd terraform
terraform destroy
```

## Project Structure

```
├── key/
│   └── ec2-rclone.pem           # SSH key (gitignored)
├── terraform/
│   ├── main.tf                   # EC2, VPC, security group, EBS
│   ├── variables.tf              # Configurable parameters
│   ├── outputs.tf                # Public IP, SSH command
│   ├── terraform.tfvars.example  # Template (safe to commit)
│   └── terraform.tfvars          # Your secrets (gitignored)
├── scripts/
│   ├── migrate.py                # Main migration entry point
│   ├── patterns.py               # Shared regex patterns (EN + TH)
│   ├── classifier.py             # Three-pass file classification
│   ├── prescan.py                # Local pre-scan estimation
│   ├── album_organizer.py        # EXIF date → album naming
│   ├── summary_reporter.py       # Migration summary reporting
│   └── requirements.txt          # Python dependencies
├── tests/
│   ├── test_classifier.py        # Classification tests
│   ├── test_album_organizer.py   # Album logic tests
│   └── test_summary.py           # Summary tests
└── .venv/                        # Python virtual environment (gitignored)
```

## Local Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r scripts/requirements.txt
pip install pytest hypothesis  # for testing

# Run tests
pytest tests/
```

## Cost Estimate

| Resource | Estimated Cost |
|---|---|
| EC2 t4g.small (Graviton) | ~$0.017/hr |
| 30 GB gp3 EBS | ~$2.40/mo |
| Gemini Flash API (Pass 3 only) | ~$15-30 total |
| Data transfer | Varies by region |

For a 950 GB migration running ~24-48 hours, expect roughly $5-10 in EC2/EBS costs plus Gemini API usage.
