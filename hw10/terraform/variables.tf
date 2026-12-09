variable "project_id" {
  description = "GCP project ID (shared across all homeworks in this course)."
  type        = string
}

variable "region" {
  description = "Region for all regional resources (load balancer, static IP, Cloud SQL)."
  type        = string
  default     = "us-central1"
}

variable "zone_a" {
  description = "Zone for the first web-server VM."
  type        = string
  default     = "us-central1-a"
}

variable "zone_b" {
  description = "Zone for the second web-server VM (must differ from zone_a, same region)."
  type        = string
  default     = "us-central1-b"
}

variable "bucket_name" {
  description = "Existing HW2 GCS bucket, reused (not created) by this configuration."
  type        = string
}

variable "db_user" {
  description = "Cloud SQL root user name."
  type        = string
  default     = "root"
}

variable "db_name" {
  description = "Application database name."
  type        = string
  default     = "requests_db"
}

variable "db_password" {
  description = "Cloud SQL root user password. No default — set only in the gitignored terraform.tfvars."
  type        = string
  sensitive   = true
}
