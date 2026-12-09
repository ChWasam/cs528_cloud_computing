# Legacy regional Network Load Balancer — matches HW8's actual architecture
# (confirmed from hw8/deploy.sh: http-health-checks + target-pools +
# forwarding-rules), not the newer backend-service/instance-group model, so
# failover behaves the same way HW8 already proved out.

resource "google_compute_http_health_check" "webserver" {
  name                = "${local.name_prefix}-basic-check"
  port                = 80
  request_path        = "/healthz"
  check_interval_sec  = 5
  timeout_sec         = 5
  unhealthy_threshold = 2
  healthy_threshold   = 2
}

resource "google_compute_target_pool" "webserver" {
  name          = "${local.name_prefix}-pool"
  region        = var.region
  health_checks = [google_compute_http_health_check.webserver.name]
  instances     = [for vm in google_compute_instance.webserver : vm.self_link]
}

resource "google_compute_forwarding_rule" "webserver" {
  name       = "${local.name_prefix}-lb-rule"
  region     = var.region
  ip_address = google_compute_address.lb_ip.address
  port_range = "80"
  target     = google_compute_target_pool.webserver.self_link
  labels     = local.common_labels
}

resource "google_compute_firewall" "allow_lb_http" {
  name          = "${local.name_prefix}-allow-http"
  network       = "default"
  direction     = "INGRESS"
  source_ranges = ["0.0.0.0/0"]
  target_tags   = [local.lb_tag]

  allow {
    protocol = "tcp"
    ports    = ["80"]
  }
}
