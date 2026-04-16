#!/bin/bash
set -euo pipefail

# --- Install rclone (ARM64 binary) ---
curl -fsSL https://downloads.rclone.org/rclone-current-linux-arm64.zip -o /tmp/rclone.zip
cd /tmp && unzip -o rclone.zip
cp /tmp/rclone-*-linux-arm64/rclone /usr/local/bin/
chmod +x /usr/local/bin/rclone

# --- Install tesseract + English language pack ---
dnf install -y tesseract tesseract-langpack-eng

# --- Install Python 3 + pip ---
dnf install -y python3 python3-pip

# --- Install Python dependencies ---
pip3 install pytesseract Pillow pillow-heif google-generativeai exifread

# --- Configure rclone remotes via environment variables ---
cat >> /etc/environment <<'ENVEOF'
RCLONE_CONFIG_ONEDRIVE_TYPE=onedrive
RCLONE_CONFIG_ONEDRIVE_TOKEN='${onedrive_token}'
RCLONE_CONFIG_GDRIVE_TYPE=drive
RCLONE_CONFIG_GDRIVE_SCOPE=drive
RCLONE_CONFIG_GDRIVE_TOKEN='${gdrive_token}'
RCLONE_CONFIG_GPHOTOS_TYPE=google photos
RCLONE_CONFIG_GPHOTOS_TOKEN='${gphotos_token}'
GEMINI_API_KEY='${gemini_api_key}'
ENVEOF

# Also export for the current session and any SSH logins
cat >> /home/ec2-user/.bashrc <<'RCEOF'
export RCLONE_CONFIG_ONEDRIVE_TYPE=onedrive
export RCLONE_CONFIG_ONEDRIVE_TOKEN='${onedrive_token}'
export RCLONE_CONFIG_GDRIVE_TYPE=drive
export RCLONE_CONFIG_GDRIVE_SCOPE=drive
export RCLONE_CONFIG_GDRIVE_TOKEN='${gdrive_token}'
export RCLONE_CONFIG_GPHOTOS_TYPE="google photos"
export RCLONE_CONFIG_GPHOTOS_TOKEN='${gphotos_token}'
export GEMINI_API_KEY='${gemini_api_key}'
RCEOF
