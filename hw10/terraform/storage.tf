# Reused from HW2 — reference only, never create/destroy this bucket here.
data "google_storage_bucket" "hw2_bucket" {
  name = var.bucket_name
}
