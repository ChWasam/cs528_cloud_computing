# --- Service accounts ---

resource "google_service_account" "webserver" {
  account_id   = "${local.name_prefix}-webserver"
  display_name = "CS528 HW10 Web Server"
}

resource "google_service_account" "listener" {
  account_id   = "${local.name_prefix}-listener"
  display_name = "CS528 HW10 Pub/Sub Listener"
}

# --- Web server: read the HW2 bucket ---

resource "google_storage_bucket_iam_member" "webserver_bucket_read" {
  bucket = data.google_storage_bucket.hw2_bucket.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.webserver.email}"
}

# --- Web server: write Cloud Logging entries (HW4 logging severities) ---

resource "google_project_iam_member" "webserver_log_writer" {
  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = "serviceAccount:${google_service_account.webserver.email}"
}

# --- Web server: connect to Cloud SQL via the connector library (HW5) ---

resource "google_project_iam_member" "webserver_cloudsql_client" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = "serviceAccount:${google_service_account.webserver.email}"
}

# Pub/Sub publish (web server) and subscribe (listener, HW4's service-b —
# unchanged, confirmed from cs528-hw4/service-b/main.py) are scoped to the
# topic/subscription themselves and declared in pubsub.tf, once those
# resources exist.
