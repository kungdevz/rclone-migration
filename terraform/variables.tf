variable "aws_region" {
  description = "AWS region to provision resources in"
  type        = string
  default     = "us-east-1"
}

variable "instance_type" {
  description = "EC2 instance type (Graviton ARM64)"
  type        = string
  default     = "t4g.small"
}

variable "volume_size" {
  description = "EBS volume size in GB for temporary OCR working storage"
  type        = number
  default     = 30
}

variable "project_name" {
  description = "Project name used for resource tagging"
  type        = string
  default     = "ec2-rclone-migration"
}

variable "ssh_public_key_path" {
  description = "Path to the SSH public key file for EC2 access"
  type        = string
  default     = "../key/ec2-rclone.pem"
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
  description = "Gemini Flash API key for Pass 3 image classification"
  type        = string
  sensitive   = true
}
