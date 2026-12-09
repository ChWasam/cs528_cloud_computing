# Two web-server VMs, one per zone, same region — otherwise identical.
resource "google_compute_instance" "webserver" {
  for_each = local.webserver_zones

  name         = "${local.name_prefix}-webserver-${each.key}"
  zone         = each.value
  machine_type = "e2-micro"
  tags         = [local.lb_tag]
  labels       = local.common_labels

  boot_disk {
    initialize_params {
      image = "debian-cloud/debian-12"
    }
  }

  network_interface {
    network = "default"
    access_config {} # ephemeral IP for SSH/debugging only — real traffic goes through the LB's reserved IP
  }

  service_account {
    email  = google_service_account.webserver.email
    scopes = ["cloud-platform"]
  }

  metadata = {
    startup-script           = file("${path.module}/../service-a/startup-script.sh")
    main-py                  = file("${path.module}/../service-a/main.py")
    requirements-txt         = file("${path.module}/../service-a/requirements.txt")
    project-id               = var.project_id
    bucket-name              = var.bucket_name
    forbidden-topic          = google_pubsub_topic.forbidden_requests.name
    instance-connection-name = google_sql_database_instance.main.connection_name
    db-user                  = var.db_user
    db-pass                  = var.db_password
    db-name                  = var.db_name
  }
}

# Pub/Sub listener (HW4's banned-country monitor, unchanged logic) — also
# doubles as the VM the provided HTTP client runs from (step 11). Ubuntu
# 24.04, not Debian 12: the provided http-client binary needs glibc >=
# 2.38, which Debian 12 (2.36) doesn't have — same fix HW9 already used for
# this exact binary (its client VM used ubuntu-2404-lts-amd64 too).
resource "google_compute_instance" "listener" {
  name         = "${local.name_prefix}-listener"
  zone         = var.zone_a
  machine_type = "e2-micro"
  labels       = local.common_labels

  boot_disk {
    initialize_params {
      image = "ubuntu-os-cloud/ubuntu-2404-lts-amd64"
    }
  }

  network_interface {
    network = "default"
    access_config {}
  }

  service_account {
    email  = google_service_account.listener.email
    scopes = ["cloud-platform"]
  }

  metadata = {
    startup-script    = file("${path.module}/../service-b/startup-script.sh")
    main-py           = file("${path.module}/../service-b/main.py")
    requirements-txt  = file("${path.module}/../service-b/requirements.txt")
    project-id        = var.project_id
    subscription-name = google_pubsub_subscription.forbidden_requests_sub.name
  }
}
