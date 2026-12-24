"""order_placed handler: writes one row per item to mart.realtime_orders."""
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
