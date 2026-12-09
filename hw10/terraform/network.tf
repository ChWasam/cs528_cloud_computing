# Reserved (static) external IP for the load balancer's forwarding rule —
# not ephemeral, so it doesn't change if the LB is recreated mid-assignment.
resource "google_compute_address" "lb_ip" {
  name   = "${local.name_prefix}-lb-ip"
  region = var.region
  labels = local.common_labels
}
