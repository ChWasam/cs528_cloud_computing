# --- Forbidden-country notifications (HW4 behavior, kept as-is) ---

resource "google_pubsub_topic" "forbidden_requests" {
  name   = "${local.name_prefix}-forbidden-requests"
  labels = local.common_labels
}

resource "google_pubsub_subscription" "forbidden_requests_sub" {
  name   = "${local.name_prefix}-forbidden-requests-sub"
  topic  = google_pubsub_topic.forbidden_requests.name
  labels = local.common_labels

  # Never auto-expire from being unused — a subscription otherwise expires
  # after ~30 days unused, which could land before grading.
  expiration_policy {
    ttl = ""
  }
}

# --- Web server publishes forbidden-country messages to the topic ---

resource "google_pubsub_topic_iam_member" "webserver_publisher" {
  topic  = google_pubsub_topic.forbidden_requests.name
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:${google_service_account.webserver.email}"
}

# --- Listener reads them off the subscription ---

resource "google_pubsub_subscription_iam_member" "listener_subscriber" {
  subscription = google_pubsub_subscription.forbidden_requests_sub.name
  role         = "roles/pubsub.subscriber"
  member       = "serviceAccount:${google_service_account.listener.email}"
}
