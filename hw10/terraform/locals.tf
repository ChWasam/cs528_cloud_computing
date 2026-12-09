locals {
  # Prefix for every resource name this config creates, and the label that
  # lets us find/verify all of it in Asset Inventory (see PLAN.md) without
  # touching resources from other homeworks.
  name_prefix = "cs528-hw10"

  common_labels = {
    homework = "hw10"
  }

  # Network tag the load-balancer firewall rule (step 8) targets.
  lb_tag = "cs528-hw10-lb"

  # Two web-server VMs, one per zone, otherwise identical — keyed by a
  # short suffix so both resource names and zones come from one map.
  webserver_zones = {
    a = var.zone_a
    b = var.zone_b
  }
}
