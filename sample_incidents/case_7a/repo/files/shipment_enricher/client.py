import time
import requests

MAX_RETRIES = 3
BACKOFF_SECONDS = 2


def track(session, shipment_id, api_key, base_url):
    for attempt in range(1, MAX_RETRIES + 1):
        resp = session.get(f"{base_url}/v2/track/{shipment_id}", headers={"X-Api-Key": api_key}, timeout=10)
        if resp.status_code == 200:
            return resp.json()["status"]
        if resp.status_code in (429, 503):
            time.sleep(BACKOFF_SECONDS)  # fixed backoff; the Retry-After header is not read
            continue
        resp.raise_for_status()
    return None  # caller writes NULL carrier_status
