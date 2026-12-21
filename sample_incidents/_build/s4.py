"""Class 4 - GCP misconfiguration: a project-wide bytes-billed cap breaks scheduled queries."""
import random

from common import Bundle, Log, commit


def build():
    rng = random.Random(1004)
    b = Bundle("inc_004_bq_bytes_billed_limit")
    b.w("meta.yaml", "incident_id: INC-SAMPLE-004\nplatform: supply-chain-analytics (BigQuery)\nreported_at: 2026-12-10T06:10:00Z\n")

    b.json("alerts/alerts.json", [
        {"id": "a-4004", "startTime": "2026-12-10T02:15:00Z", "severity": "WARNING",
         "resource": {"labels": {"service_name": "dataflow_stock_stream"}}, "summary": "worker pool resized 4 -> 8"},
        {"id": "a-4001", "startTime": "2026-12-10T04:21:00Z", "severity": "ERROR",
         "resource": {"labels": {"service_name": "scheduled_query_inventory"}}, "summary": "scheduled query failed after 3 attempts"},
        {"id": "a-4002", "startTime": "2026-12-10T06:00:00Z", "severity": "CRITICAL",
         "resource": {"labels": {"service_name": "mart_inventory"}}, "summary": "mart_inventory last updated 26h ago; freshness SLA is 24h"},
        {"id": "a-4003", "startTime": "2026-12-10T06:10:00Z", "severity": "WARNING",
         "resource": {"labels": {"service_name": "dashboard_ops"}}, "summary": "inventory tiles show stale timestamp"}])

    sq = Log("scheduled_query_inventory", "gcp", "bigquery_scheduled_query")
    sq.add("2026-12-09 04:00:02", "INFO", "query started; estimated bytes processed 42949672960")
    sq.add("2026-12-09 04:06:40", "INFO", "query succeeded; bytes_billed=42949672960 rows_written=2210344")
    sq.add("2026-12-10 04:00:02", "INFO", "query started; estimated bytes processed 43410112512")
    sq.add("2026-12-10 04:00:03", "ERROR", "Query exceeded limit for bytes billed: 1000000000. 43410112512 or higher required. (attempt 1/3)")
    sq.add("2026-12-10 04:10:03", "ERROR", "Query exceeded limit for bytes billed: 1000000000. 43410112512 or higher required. (attempt 2/3)")
    sq.add("2026-12-10 04:20:04", "ERROR", "Query exceeded limit for bytes billed: 1000000000. 43410112512 or higher required. (attempt 3/3)")
    sq.add("2026-12-10 04:20:05", "ERROR", "scheduled query failed after 3 attempts")
    b.log("logs/scheduled_query_inventory.log", sq)

    df = Log("dataflow_stock_stream", "gcp", "dataflow_step")
    df.add("2026-12-10 02:14:50", "WARNING", "autoscaling: worker pool resized from 4 to 8 due to backlog")
    df.add("2026-12-10 02:20:10", "INFO", "backlog cleared; workers stable")
    df.noise(rng, "2026-12-09 20:00:00", "2026-12-10 06:00:00", 30)
    b.log("logs/dataflow_stock_stream.log", df)

    mart = Log("mart_inventory", "colon")
    mart.add("2026-12-09 04:07:00", "INFO", "refresh complete rows=2210344")
    mart.add("2026-12-10 06:00:00", "WARNING", "freshness check: last successful refresh 2026-12-09T04:07:00Z")
    mart.noise(rng, "2026-12-09 05:00:00", "2026-12-10 06:00:00", 15)
    b.log("logs/mart_inventory.log", mart)

    b.csv("runs/runs.csv", ["pipeline", "run_id", "status", "start_time", "bytes_billed", "error"], [
        ["scheduled_query_inventory", "sq-1207", "SUCCEEDED", "2026-12-07T04:00:02Z", 42811392000, ""],
        ["scheduled_query_inventory", "sq-1208", "SUCCEEDED", "2026-12-08T04:00:02Z", 42903457792, ""],
        ["scheduled_query_inventory", "sq-1209", "SUCCEEDED", "2026-12-09T04:00:02Z", 42949672960, ""],
        ["scheduled_query_inventory", "sq-1210a", "FAILED", "2026-12-10T04:00:02Z", 0, "bytes billed limit exceeded"],
        ["scheduled_query_inventory", "sq-1210b", "FAILED", "2026-12-10T04:10:02Z", 0, "bytes billed limit exceeded"],
        ["scheduled_query_inventory", "sq-1210c", "FAILED", "2026-12-10T04:20:02Z", 0, "bytes billed limit exceeded"]])

    b.jsonl("changes/changes.jsonl", [
        {"ts": "2026-12-08T09:00:00Z", "id": "TF-912", "type": "infra", "service": "dataflow_stock_stream",
         "message": "terraform apply: dataflow max_workers 8 -> 12", "author": "ravi.k"},
        {"ts": "2026-12-09T15:00:00Z", "id": "TF-918", "type": "infra", "service": "bigquery",
         "message": "terraform apply: cost control FIN-77 - default maximum_bytes_billed set to 1000000000 for project analytics-prod",
         "author": "finops-bot"}])

    b.w("config/bigquery_defaults.tfvars",
        "# BigQuery project defaults (managed by terraform)\nproject = \"analytics-prod\"\nlocation = \"EU\"\n"
        "maximum_bytes_billed = 1000000000   # FIN-77 cost control (1 GB)\nscheduled_query_overrides = {}\n")
    b.w("config/scheduled_query_inventory.yaml",
        "name: scheduled_query_inventory\nschedule: \"every day 04:00\"\ndestination: mart.inventory\nquery_file: sql/inventory_rollup.sql\n"
        "partition_filter: none\n")

    b.jsonl("repo/commits.jsonl", [
        commit("2026-12-08 08:45:00", "ravi.k", "dataflow: raise max_workers to 12", [("dataflow.tfvars", "")]),
        commit("2026-12-09 14:40:00", "finops-bot", "cost control: cap default bytes billed (FIN-77)",
               [("bigquery_defaults.tfvars",
                 "@@ -3,4 +3,4 @@ location = \"EU\"\n-maximum_bytes_billed = 0   # unlimited\n+maximum_bytes_billed = 1000000000   # FIN-77 cost control (1 GB)\n"
                 " scheduled_query_overrides = {}\n")])])

    b.w("dependencies.yaml",
        "nodes:\n  - name: raw_inventory\n    downstream: [scheduled_query_inventory]\n  - name: scheduled_query_inventory\n    downstream: [mart_inventory]\n"
        "  - name: mart_inventory\n    downstream: [dashboard_ops]\n  - name: dataflow_stock_stream\n    downstream: [raw_inventory]\n")

    b.w("past_incidents/2025-08-slot-quota.md",
        "# Scheduled queries slow due to slot quota\nDate: 2025-08-19\n\nRoot cause: reservation slots exhausted by an ad-hoc analyst query.\n"
        "Resolution: moved ad-hoc work to a separate reservation; no config change to the scheduled query.\n")
    b.json("past_incidents/2025-12-cost-cap.json", {
        "id": "INC-0950", "title": "Billing cap blocked nightly job", "date": "2025-12-02",
        "root_cause": "per-project bytes billed limit lower than job size", "resolution": "raised the limit for the job via override"})

    b.expected(
        failure_class="gcp_service",
        first_affected_component="scheduled_query_inventory",
        symptom="mart_inventory stale (>24h); ops dashboard inventory tiles stale",
        root_cause="TF-918 (FIN-77) set project default maximum_bytes_billed to 1 GB. The nightly scheduled query bills ~43 GB, so every attempt "
                   "failed with 'Query exceeded limit for bytes billed' and mart_inventory was not refreshed.",
        where="terraform config: bigquery_defaults.tfvars maximum_bytes_billed (no override for scheduled_query_inventory)",
        causal_chain=["bytes billed cap set to 1 GB", "scheduled query needs ~43 GB", "3 attempts fail", "mart_inventory not refreshed", "dashboard stale"],
        key_evidence=["changes/changes.jsonl TF-918", "config/bigquery_defaults.tfvars", "logs/scheduled_query_inventory.log errors",
                      "runs/runs.csv FAILED rows", "repo/commits.jsonl diff"],
        red_herrings=["dataflow autoscaling warning", "TF-912 max_workers change"],
        recommended_fix="Add a per-query maximum_bytes_billed override (~64 GB) for scheduled_query_inventory or raise the default; also partition-prune "
                        "the query. Rerun the scheduled query; coordinate with FinOps.")
