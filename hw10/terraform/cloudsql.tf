# New, temporary instance for HW10 — nothing exists to reuse (HW5's was
# already deleted, confirmed via `gcloud sql instances list`). Destroyed at
# teardown, so deletion_protection is explicitly off and the tier is the
# cheapest available rather than HW5's larger db-custom-4-16384.

resource "google_sql_database_instance" "main" {
  name                = "${local.name_prefix}-sql"
  database_version    = "MYSQL_8_4"
  region              = var.region
  deletion_protection = false

  settings {
    tier              = "db-f1-micro"
    edition           = "ENTERPRISE" # db-f1-micro (shared-core) isn't valid under ENTERPRISE_PLUS, the project default
    availability_type = "ZONAL"
    user_labels       = local.common_labels

    backup_configuration {
      enabled = true
    }

    ip_configuration {
      ipv4_enabled = true
    }
  }
}

resource "google_sql_database" "requests_db" {
  name     = var.db_name
  instance = google_sql_database_instance.main.name
}

resource "google_sql_user" "root" {
  name     = var.db_user
  instance = google_sql_database_instance.main.name
  password = var.db_password
}
