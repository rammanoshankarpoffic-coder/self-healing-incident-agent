resource "google_pubsub_subscription" "orders_events_sub" {
  name  = "orders_events_sub"
  topic = google_pubsub_topic.orders_events.name

  ack_deadline_seconds    = 30
  enable_message_ordering = true

  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }
}
