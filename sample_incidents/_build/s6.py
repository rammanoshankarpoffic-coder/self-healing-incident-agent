"""Unseen class - queue backlog: one poison message blocks an ordered Pub/Sub subscription."""
import random
from datetime import timedelta

from common import Bundle, Log, commit, iso, t

HANDLER = '''"""order_placed handler: writes one row per item to mart.realtime_orders."""
import json
import logging

from consumer.bq import insert_rows

log = logging.getLogger("order_events_consumer")


def parse(message_data: bytes) -> dict:
    return json.loads(message_data.decode("utf-8"))


def handle(event: dict) -> None:
    """Called once per delivered message. Any exception nacks the message."""
    rows = []
    for item in event["items"]:
        rows.append({
            "order_id": event["order_id"],
            "sku": item["sku"],
            "qty": item["qty"],
            "payment_method": event["payment_method"],
        })
    insert_rows("mart.realtime_orders", rows)
    log.info("inserted %d rows for order %s", len(rows), event["order_id"])
'''
HANDLER_LINE = next(i for i, ln in enumerate(HANDLER.splitlines(), 1) if 'for item in event["items"]' in ln)

SUB_TF = '''resource "google_pubsub_subscription" "orders_events_sub" {
  name  = "orders_events_sub"
  topic = google_pubsub_topic.orders_events.name

  ack_deadline_seconds    = 30
  enable_message_ordering = true

  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }
}
'''

CHECKOUT_DIFF = ('@@ -18,7 +18,7 @@ def build_event(order):\n     return {\n         "order_id": order.id,\n'
                 '-        "items": [item_to_dict(i) for i in order.items],\n'
                 '+        "items": [item_to_dict(i) for i in order.items] if order.items else None,\n'
                 '         "payment_method": order.payment_method,\n     }\n')


def at(base: str, secs: int) -> str:
    return (t(base) + timedelta(seconds=secs)).strftime("%Y-%m-%d %H:%M:%S")


def build():
    rng = random.Random(1006)
    b = Bundle("inc_006_queue_backlog_poison_message")
    b.w("meta.yaml", "incident_id: INC-SAMPLE-006\nplatform: storefront-realtime (Pub/Sub, Cloud Run, BigQuery)\n"
                     "reported_at: 2026-12-10T10:50:00Z\n")

    b.json("alerts/alerts.json", [
        {"id": "a-6005", "createTime": "2026-12-10T09:12:10Z", "severity": "WARNING", "service_name": "ops_dashboard",
         "description": "tile render slow: 6.1s (threshold 3s)"},
        {"id": "a-6002", "createTime": "2026-12-10T10:17:20Z", "severity": "ERROR", "service_name": "orders_events_sub",
         "description": "oldest_unacked_message_age 1809s exceeds 1800s"},
        {"id": "a-6003", "createTime": "2026-12-10T10:20:00Z", "severity": "ERROR", "service_name": "mart_realtime_orders",
         "description": "freshness SLA breach: newest row is 33 min old (SLA 30 min)"},
        {"id": "a-6006", "createTime": "2026-12-10T10:30:00Z", "severity": "WARNING", "service_name": "orders_events_sub",
         "description": "num_undelivered_messages 9800 exceeds 5000"},
        {"id": "a-6004", "createTime": "2026-12-10T10:35:00Z", "severity": "CRITICAL", "service_name": "ops_dashboard",
         "description": "Live orders tile has not updated for 48 minutes"}])

    # consumer: normal until 09:47:12, then the same message fails again and again (exponential backoff)
    con = Log("order_events_consumer")
    con.noise(rng, "2026-12-10 08:30:00", "2026-12-10 09:47:08", 40,
              ["processed message_id=m-{id} ordering_key=orders-stream attempt=1 latency={ms}ms"])
    con.add("2026-12-10 09:47:12", "INFO", "processed message_id=m-8841206 ordering_key=orders-stream attempt=1 latency=41ms")
    delays = [10, 20, 40, 80, 160, 320, 600, 600, 600, 600, 600, 600, 600]
    offset = 0
    for attempt in range(1, 14):
        when = at("2026-12-10 09:47:13", offset)
        con.add(when, "ERROR",
                f"handler failed message_id=m-8841207 delivery_attempt={attempt}\n"
                "Traceback (most recent call last):\n"
                "  File \"/app/consumer/runner.py\", line 88, in process\n    handle(parse(message.data))\n"
                f"  File \"/app/consumer/handlers/order_placed.py\", line {HANDLER_LINE}, in handle\n"
                "    for item in event[\"items\"]:\nTypeError: 'NoneType' object is not iterable")
        con.add(when, "WARNING", f"nack message_id=m-8841207; next delivery in {delays[attempt - 1]}s")
        offset += delays[attempt - 1]
    for minute in range(10, 70, 10):
        con.add(at("2026-12-10 09:47:13", minute * 60), "INFO", "pull loop: delivered_last_600s=0 outstanding=1")
    b.log("logs/order_events_consumer.log", con)

    chk = Log("checkout_service", "colon")
    chk.add("2026-12-09 15:21:05", "INFO", "service started version=2.31.0 gift_card_only_orders=enabled")
    chk.noise(rng, "2026-12-10 08:40:00", "2026-12-10 10:58:00", 45,
              ["published order_placed message_id=m-{id} items=2 ordering_key=orders-stream"])
    chk.add("2026-12-10 09:47:10", "INFO", "published order_placed message_id=m-8841206 items=2 ordering_key=orders-stream")
    chk.add("2026-12-10 09:47:11", "INFO", "published order_placed message_id=m-8841207 items=null payment_method=gift_card_only ordering_key=orders-stream")
    chk.add("2026-12-10 09:47:11", "INFO", "published order_placed message_id=m-8841208 items=1 ordering_key=orders-stream")
    b.log("logs/checkout_service.log", chk)

    wh = Log("warehouse_bq")
    wh.add("2026-12-10 09:30:05", "WARNING", "streaming insert latency 1.8s (threshold 1.0s)")
    wh.noise(rng, "2026-12-10 08:30:00", "2026-12-10 09:47:00", 25, ["streaming insert ok rows=2 latency={ms}ms"])
    wh.add("2026-12-10 09:47:12", "INFO", "streaming insert ok rows=2 latency=64ms")
    b.log("logs/warehouse_bq.log", wh)

    dash = Log("ops_dashboard", "json")
    dash.add("2026-12-10 09:12:10", "WARNING", "tile render slow: 6.1s (threshold 3s)")
    dash.add("2026-12-10 10:35:02", "WARNING", "tile live_orders: newest row is 48 min old")
    dash.noise(rng, "2026-12-10 08:00:00", "2026-12-10 10:45:00", 25)
    b.log("logs/ops_dashboard.log", dash)

    b.json("runs/runs.json", [
        {"pipeline": "orders_compaction", "run_id": f"oc-{h:02d}00", "status": "succeeded",
         "started_at": f"2026-12-10T{h:02d}:00:04Z", "rows_written": rows}
        for h, rows in ((6, 10211), (7, 11240), (8, 12877), (9, 12130), (10, 7954))])

    b.json("changes/changes.json", {"changes": [
        {"time": "2026-12-02T10:00:00Z", "id": "CHG-5071", "type": "deploy", "service": "order_events_consumer",
         "message": "consumer: bump google-cloud-pubsub 2.18 -> 2.21", "author": "anita.s"},
        {"time": "2026-12-05T11:05:00Z", "id": "CHG-5090", "type": "infra", "service": "orders_events_sub",
         "message": "subscription orders_events_sub: ack deadline 20s -> 30s", "author": "ravi.k"},
        {"time": "2026-12-09T14:05:00Z", "id": "CHG-5118", "type": "deploy", "service": "ops_dashboard",
         "message": "ops_dashboard: add tooltip to live orders tile", "author": "mei.l"},
        {"time": "2026-12-09T15:20:00Z", "id": "CHG-5120", "type": "deploy", "service": "checkout_service",
         "message": "Deploy checkout_service 2.31.0: support gift-card-only orders", "author": "mei.l"}]})

    b.w("config/orders_events_sub.yaml",
        "subscription: orders_events_sub\ntopic: orders_events\nack_deadline_seconds: 30\nmessage_ordering: true   # producer sets one ordering key: orders-stream\n"
        "retry_policy:\n  minimum_backoff: 10s\n  maximum_backoff: 600s\ndead_letter_policy: none\n")
    b.w("config/order_events_consumer.yaml",
        "service: order_events_consumer\nhandler: handlers.order_placed.handle\non_error: nack\ncloud_run:\n  min_instances: 2\n  max_instances: 10\n  cpu: 1\n")

    b.w("repo/files/services/consumer/handlers/order_placed.py", HANDLER)
    b.w("repo/files/infra/orders_events_sub.tf", SUB_TF)
    b.jsonl("repo/commits.jsonl", [
        commit("2026-12-02 09:30:00", "anita.s", "consumer: bump google-cloud-pubsub 2.18 -> 2.21",
               [("services/consumer/requirements.txt", "-google-cloud-pubsub==2.18.4\n+google-cloud-pubsub==2.21.1\n")]),
        commit("2026-12-05 11:00:00", "ravi.k", "orders_events_sub: ack deadline 20s -> 30s",
               [("infra/orders_events_sub.tf", "-  ack_deadline_seconds    = 20\n+  ack_deadline_seconds    = 30\n")]),
        commit("2026-12-08 17:00:00", "priya.n", "docs: consumer runbook", [("docs/consumer.md", "")]),
        commit("2026-12-09 14:50:00", "mei.l", "checkout: support gift-card-only orders",
               [("services/checkout/events/order_placed.py", CHECKOUT_DIFF)])])

    b.w("dependencies.dot",
        "digraph deps {\n  checkout_service -> orders_events_sub;\n  orders_events_sub -> order_events_consumer;\n"
        "  order_events_consumer -> warehouse_bq;\n  warehouse_bq -> mart_realtime_orders;\n"
        "  mart_realtime_orders -> ops_dashboard;\n  mart_realtime_orders -> orders_compaction;\n}\n")

    t0 = t("2026-12-10 09:47:11")
    cur, end, rows = t("2026-12-10 09:30:00"), t("2026-12-10 10:55:00"), []
    while cur <= end:
        el = (cur - t0).total_seconds()
        blocked = el > 0
        rows += [[iso(cur), "orders_events_sub", "num_undelivered_messages", 40 + int(3.3 * el) if blocked else 35 + rng.randint(0, 25)],
                 [iso(cur), "orders_events_sub", "oldest_unacked_message_age_seconds", int(el) if blocked else rng.randint(1, 4)],
                 [iso(cur), "order_events_consumer", "acks_per_second", 0.0 if blocked else round(3.1 + rng.random() * 0.4, 1)],
                 [iso(cur), "order_events_consumer", "cpu_utilization", round(0.02 + rng.random() * 0.01, 2) if blocked else round(0.33 + rng.random() * 0.06, 2)],
                 [iso(cur), "order_events_consumer", "instance_count", 2]]
        cur += timedelta(minutes=5)
    b.csv("metrics/pubsub_and_consumer.csv", ["timestamp", "component", "metric", "value"], rows)

    b.w("past_incidents/2025-09-poison-message.md",
        "# Consumer stuck on a malformed event\nDate: 2025-09-16\n\nImpact: live dashboards stale for 2 hours.\n"
        "Root cause: a producer change sent a null list; the consumer raised on it and nacked forever. The subscription had no dead-letter policy and ordering was on, "
        "so one bad message blocked every later message.\n"
        "Resolution: made parsing null-safe, added a dead-letter topic (max 5 delivery attempts) with an alert, replayed the backlog.\n")
    b.json("past_incidents/2025-03-autoscale-cap.json", {
        "id": "INC-0820", "title": "Backlog because consumer max instances was too low", "date": "2025-03-11",
        "root_cause": "Cloud Run max_instances cap reached during a traffic spike (CPU saturated)", "resolution": "raised max_instances from 3 to 10"})

    b.expected(
        failure_class="framework_or_application_code",
        first_affected_component="order_events_consumer (one message fails on every redelivery)",
        symptom="Live orders dashboard stale; mart_realtime_orders freshness breach; Pub/Sub oldest unacked age > 30 min and backlog growing, while consumer CPU is near zero",
        root_cause="CHG-5120 (checkout 2.31.0, 'support gift-card-only orders') sends items=null for gift-card-only orders. The consumer handler iterates event['items'] "
                   "without a null check, so message m-8841207 raises TypeError and is nacked. The subscription has message ordering on with a single ordering key and no "
                   "dead-letter policy, so the poisoned message is redelivered with backoff and blocks every later message.",
        where="services/consumer/handlers/order_placed.py (event['items'] not null-safe); infra/orders_events_sub.tf (no dead_letter_policy, single ordering key); contract: producer sends null instead of []",
        causal_chain=["checkout 2.31.0 emits items=null for a gift-card-only order", "consumer raises TypeError and nacks m-8841207", "ordering key orders-stream is blocked, redelivery backoff up to 600s",
                      "no messages acked; backlog and oldest-unacked age grow", "mart_realtime_orders stops updating", "ops dashboard live tile stale"],
        key_evidence=["logs/checkout_service.log items=null", "logs/order_events_consumer.log TypeError and delivery_attempt counter", "repo/commits.jsonl checkout diff",
                      "metrics/pubsub_and_consumer.csv backlog up, acks 0, CPU ~0.02, instances flat", "config/orders_events_sub.yaml dead_letter_policy none, ordering on",
                      "repo/files/services/consumer/handlers/order_placed.py"],
        red_herrings=["CHG-5071 pubsub library bump", "CHG-5090 ack deadline change", "ops_dashboard slow tile warning at 09:12", "warehouse_bq latency warning at 09:30",
                      "autoscaling cap (past incident INC-0820): instance_count flat and CPU low, so not the cause"],
        recommended_fix="1) Make the handler null-safe (for item in event.get('items') or []) and deploy; the backlog then drains by itself. "
                        "2) Add a dead-letter topic with max_delivery_attempts=5 and an alert on it. 3) Agree the event contract with checkout (empty list, not null). "
                        "Validate: oldest_unacked_message_age falls to 0, mart freshness recovers. Rollback: revert the handler change.")