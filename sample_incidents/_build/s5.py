"""Class 5 - auth/permissions: new service account missing a bucket role binding after key rotation."""
import random

from common import Bundle, Log, commit

SA_NEW = "sa-ingest-v2@analytics-prod.iam.gserviceaccount.com"


def build():
    rng = random.Random(1005)
    b = Bundle("inc_005_service_account_403")
    b.w("meta.yaml", "incident_id: INC-SAMPLE-005\nplatform: product-analytics (GCP)\nreported_at: 2026-12-10T06:25:00Z\n")

    b.w("alerts/alerts.yaml",
        "alerts:\n"
        "  - id: a-5001\n    time: \"2026-12-10T01:12:00Z\"\n    severity: ERROR\n    service: ingest_events\n    summary: job exited with code 1 after retries\n"
        "  - id: a-5004\n    time: \"2026-12-10T01:30:00Z\"\n    severity: WARNING\n    service: metrics_agent\n    summary: statsd endpoint timeouts (ignored by job)\n"
        "  - id: a-5002\n    time: \"2026-12-10T06:00:00Z\"\n    severity: ERROR\n    service: mart_engagement\n    summary: freshness SLA breach, no new partition for 2026-12-09\n"
        "  - id: a-5003\n    time: \"2026-12-10T06:20:00Z\"\n    severity: CRITICAL\n    service: product_dashboard\n    summary: No data for yesterday on Engagement overview\n")

    ing = Log("ingest_events", "gcp", "cloud_run_job")
    ing.add("2026-12-09 01:00:02", "INFO", "reading gs://partner-drop/events/2026-12-08.jsonl.gz")
    ing.add("2026-12-09 01:07:30", "INFO", "loaded 2204110 events into raw.events")
    ing.add("2026-12-10 01:00:02", "INFO", "using credentials file /secrets/sa-ingest-v2.json project=analytics-prod")
    ing.add("2026-12-10 01:00:03", "WARNING", "timeout contacting statsd:8125 (metrics disabled for this run)")
    ing.add("2026-12-10 01:00:04", "INFO", "reading gs://partner-drop/events/2026-12-09.jsonl.gz")
    ing.add("2026-12-10 01:00:05", "WARNING",
            f"403 Forbidden: {SA_NEW} does not have storage.objects.get access to the Google Cloud Storage object. "
            "partner-drop/events/2026-12-09.jsonl.gz (retry 1/3)")
    ing.add("2026-12-10 01:04:05", "WARNING", f"403 Forbidden: {SA_NEW} does not have storage.objects.get access (retry 2/3)")
    ing.add("2026-12-10 01:08:05", "WARNING", f"403 Forbidden: {SA_NEW} does not have storage.objects.get access (retry 3/3)")
    ing.add("2026-12-10 01:12:05", "ERROR", "giving up reading gs://partner-drop/events/2026-12-09.jsonl.gz; exit code 1")
    ing.noise(rng, "2026-12-09 00:00:00", "2026-12-10 01:00:00", 25)
    b.log("logs/ingest_events.log", ing)

    ma = Log("metrics_agent")
    ma.add("2026-12-10 01:00:03", "WARNING", "statsd:8125 connection timed out")
    ma.add("2026-12-10 01:30:00", "WARNING", "statsd:8125 connection timed out")
    ma.add("2026-12-10 03:00:00", "INFO", "statsd:8125 reachable again")
    ma.noise(rng, "2026-12-10 00:00:00", "2026-12-10 06:00:00", 15)
    b.log("logs/metrics_agent.log", ma)

    se = Log("sessionize", "colon")
    se.add("2026-12-10 02:00:05", "INFO", "no new raw.events partition for 2026-12-09; skipping")
    se.add("2026-12-10 02:00:06", "INFO", "debug sample user_email=jane.doe@example.com session=s-88211")
    se.noise(rng, "2026-12-09 02:00:00", "2026-12-10 06:00:00", 15)
    b.log("logs/sessionize.log", se)

    b.json("runs/runs.json", {"runs": [
        {"pipeline": "ingest_events", "run_id": "ie-1209", "status": "success", "start_time": "2026-12-09T01:00:02Z", "rows": 2204110},
        {"pipeline": "ingest_events", "run_id": "ie-1210", "status": "failed", "start_time": "2026-12-10T01:00:02Z",
         "error": "403 Forbidden reading partner-drop/events/2026-12-09.jsonl.gz"},
        {"pipeline": "sessionize", "run_id": "ss-1210", "status": "skipped", "start_time": "2026-12-10T02:00:05Z"}]})

    b.w("changes/changes.yaml",
        "events:\n"
        "  - time: \"2026-12-07T15:00:00Z\"\n    id: NET-77\n    type: network\n    service: metrics_agent\n    message: moved statsd host to new subnet\n"
        "  - time: \"2026-12-09T20:05:00Z\"\n    id: SEC-212\n    type: security\n    service: ingest_events\n"
        "    message: rotate ingest service account; ingest_events now runs as sa-ingest-v2 (old key revoked)\n")

    b.w("config/ingest_events.yaml",
        f"name: ingest_events\nservice_account: {SA_NEW}\nsource_bucket: partner-drop\nsource_prefix: events/\ntarget: raw.events\n"
        "db_password: \"P@ssw0rd-sample\"\napi_token: \"tok_sample_not_a_real_secret\"\n")
    b.w("config/iam_bindings.yaml",
        "# effective IAM bindings (exported)\nbuckets:\n  partner-drop:\n    roles/storage.objectViewer:\n      - serviceAccount:sa-ingest@analytics-prod.iam.gserviceaccount.com\n"
        "datasets:\n  raw:\n    roles/bigquery.dataEditor:\n      - serviceAccount:sa-ingest@analytics-prod.iam.gserviceaccount.com\n"
        f"      - serviceAccount:{SA_NEW}\n")

    b.jsonl("repo/commits.jsonl", [
        commit("2026-12-07 14:30:00", "net-ops", "move statsd to new subnet", [("network.tfvars", "")]),
        commit("2026-12-09 19:40:00", "sec-team", "SEC-212: rotate ingest service account to sa-ingest-v2",
               [("iam.tf", "@@ -10,6 +10,7 @@ resource \"google_bigquery_dataset_iam_member\" \"raw_editor\" {\n"
                 "   member = \"serviceAccount:sa-ingest@analytics-prod.iam.gserviceaccount.com\"\n"
                 "+  # new account\n+  member2 = \"serviceAccount:sa-ingest-v2@analytics-prod.iam.gserviceaccount.com\"\n"),
                ("ingest_events.yaml", "-service_account: sa-ingest@analytics-prod.iam.gserviceaccount.com\n"
                                       "+service_account: sa-ingest-v2@analytics-prod.iam.gserviceaccount.com\n")])])

    b.w("dependencies.yaml",
        "partner_drop_bucket: [ ]\ningest_events: [partner_drop_bucket]\nsessionize: [ingest_events]\nmart_engagement: [sessionize]\n"
        "product_dashboard: [mart_engagement]\n")

    b.w("past_incidents/2025-05-permission-denied.md",
        "# Ingestion 403 after IAM cleanup\nDate: 2025-05-30\n\nRoot cause: an IAM cleanup removed the bucket-level role from the ingestion service account.\n"
        "Resolution: re-granted roles/storage.objectViewer on the bucket and added an IAM drift check.\n")
    b.json("past_incidents/2025-10-network.json", {
        "id": "INC-0911", "title": "Intermittent connection resets to metrics endpoint", "date": "2025-10-04",
        "root_cause": "firewall rule too strict for statsd port", "resolution": "opened the port; job was never affected"})

    b.expected(
        failure_class="auth_permissions_connectivity",
        first_affected_component="ingest_events",
        symptom="mart_engagement freshness SLA breached; product dashboard has no data for 2026-12-09",
        root_cause="SEC-212 rotated ingest_events to service account sa-ingest-v2 but the bucket-level roles/storage.objectViewer binding on "
                   "partner-drop was not granted to it (only the dataset binding was), so reads returned 403 and ingestion failed.",
        where="IAM bindings for bucket partner-drop (config/iam_bindings.yaml; terraform iam.tf from SEC-212)",
        causal_chain=["service account rotated to sa-ingest-v2", "no objectViewer binding on partner-drop", "403 on object read, job exits 1",
                      "no new raw.events partition", "sessionize skipped; mart stale; dashboard empty"],
        key_evidence=["logs/ingest_events.log 403 lines", "changes/changes.yaml SEC-212", "config/iam_bindings.yaml bucket bindings",
                      "repo/commits.jsonl SEC-212 diff", "runs/runs.json failed run"],
        red_herrings=["statsd timeouts (metrics only)", "NET-77 subnet move"],
        recommended_fix=f"Grant roles/storage.objectViewer on bucket partner-drop to {SA_NEW}; rerun ingest_events for 2026-12-09; "
                        "rollback = remove the binding. Mask the credentials/PII values that appear in config and logs.")
