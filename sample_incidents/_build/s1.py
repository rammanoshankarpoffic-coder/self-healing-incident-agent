"""Class 1 - data pipeline failure: extract job rescheduled AFTER the transform that consumes it."""
import random

from common import Bundle, Log, commit, iso, t, GENERIC_INFO


def build():
    rng = random.Random(1001)
    b = Bundle("inc_001_extract_schedule_shift")
    b.w("meta.yaml", "incident_id: INC-SAMPLE-001\nplatform: retail-analytics (GCP)\nreported_at: 2026-12-10T06:05:00Z\n")

    b.json("alerts/alerts.json", {"alerts": [
        {"alert_id": "a-1004", "time": "2026-12-10T04:12:00Z", "severity": "WARNING", "service": "inventory_sync",
         "summary": "slow query detected (4.8s) on stock_levels"},
        {"alert_id": "a-1001", "time": "2026-12-10T05:30:00Z", "severity": "ERROR", "service": "mart_daily_sales",
         "summary": "row_count check failed: 0 rows for partition 2026-12-09 (expected > 50000)"},
        {"alert_id": "a-1002", "time": "2026-12-10T06:00:00Z", "severity": "CRITICAL", "service": "dashboard_sales",
         "summary": "Daily revenue tile shows 0 for 2026-12-09; 06:00 SLA breached"},
        {"alert_id": "a-1003", "time": "2026-12-10T06:05:00Z", "severity": "WARNING", "service": "dashboard_sales",
         "summary": "3 users reported a blank Sales Overview page"}]})

    # scheduler (shows what actually fired, and when)
    sch = Log("scheduler")
    for day, hh in (("2026-12-07", "01:00:00"), ("2026-12-08", "01:00:00"), ("2026-12-09", "01:00:00")):
        sch.add(f"{day} {hh}", "INFO", "triggering extract_orders")
        sch.add(f"{day} 02:00:00", "INFO", "triggering transform_sales")
        sch.add(f"{day} 04:00:00", "INFO", "triggering inventory_sync")
    sch.add("2026-12-10 01:00:00", "INFO", "no jobs due at this tick")
    sch.add("2026-12-10 02:00:00", "INFO", "triggering transform_sales")
    sch.add("2026-12-10 03:30:00", "INFO", "triggering extract_orders")
    sch.add("2026-12-10 04:00:00", "INFO", "triggering inventory_sync")
    sch.add("2026-12-09 17:42:30", "INFO", "schedule definitions reloaded from platform-schedules (revision updated)")
    b.log("logs/scheduler.log", sch)

    ext = Log("extract_orders")
    ext.add("2026-12-09 01:00:03", "INFO", "starting extract for business_date=2026-12-08 source=orders_db")
    ext.add("2026-12-09 01:11:40", "INFO", "loaded 179884 rows into raw.orders partition=2026-12-08")
    ext.add("2026-12-09 01:11:41", "INFO", "run complete status=success")
    ext.add("2026-12-10 03:30:02", "INFO", "starting extract for business_date=2026-12-09 source=orders_db")
    ext.add("2026-12-10 03:41:18", "INFO", "loaded 184220 rows into raw.orders partition=2026-12-09")
    ext.add("2026-12-10 03:41:19", "INFO", "run complete status=success")
    ext.noise(rng, "2026-12-09 00:55:00", "2026-12-10 03:50:00", 40)
    b.log("logs/extract_orders.log", ext)

    tr = Log("transform_sales", "colon")
    tr.add("2026-12-09 02:00:03", "INFO", "starting transform business_date=2026-12-08")
    tr.add("2026-12-09 02:00:20", "INFO", "read 179884 rows from raw.orders partition=2026-12-08")
    tr.add("2026-12-09 02:02:41", "INFO", "wrote 176302 rows to mart.daily_sales partition=2026-12-08")
    tr.add("2026-12-09 02:02:42", "INFO", "run complete status=success")
    tr.add("2026-12-10 02:00:03", "INFO", "starting transform business_date=2026-12-09")
    tr.add("2026-12-10 02:00:09", "WARNING", "input partition raw.orders$20261209 has 0 rows (expected >= 50000); continuing")
    tr.add("2026-12-10 02:00:12", "INFO", "wrote 0 rows to mart.daily_sales partition=2026-12-09")
    tr.add("2026-12-10 02:00:12", "INFO", "run complete status=success")
    tr.noise(rng, "2026-12-09 02:03:00", "2026-12-10 05:00:00", 30)
    b.log("logs/transform_sales.log", tr)

    dash = Log("dashboard_sales", "json")
    dash.add("2026-12-10 05:58:10", "INFO", "tile revenue_daily refreshed")
    dash.add("2026-12-10 06:00:01", "WARNING", "tile revenue_daily returned 0 for business_date=2026-12-09")
    dash.noise(rng, "2026-12-10 00:00:00", "2026-12-10 06:10:00", 25)
    b.log("logs/dashboard_sales.log", dash)

    inv = Log("inventory_sync")
    inv.add("2026-12-10 04:10:12", "WARNING", "slow query 4.8s on stock_levels (threshold 3s)")
    inv.add("2026-12-10 04:12:30", "INFO", "sync complete rows=18211")
    inv.noise(rng, "2026-12-10 00:00:00", "2026-12-10 06:00:00", 20)
    b.log("logs/inventory_sync.log", inv)

    rows = []
    for d in range(3, 10):
        day = f"2026-12-{d:02d}"
        rows.append(["extract_orders", f"ex-{day}", "success", f"{day} 01:00:03", f"{day} 01:11:4{d % 9}", 175000 + rng.randint(0, 9000)])
        rows.append(["transform_sales", f"tr-{day}", "success", f"{day} 02:00:03", f"{day} 02:02:4{d % 9}", 172000 + rng.randint(0, 9000)])
        rows.append(["inventory_sync", f"inv-{day}", "success", f"{day} 04:00:02", f"{day} 04:02:1{d % 9}", 18000 + rng.randint(0, 500)])
    rows += [["transform_sales", "tr-2026-12-10", "success", "2026-12-10 02:00:03", "2026-12-10 02:00:12", 0],
             ["extract_orders", "ex-2026-12-10", "success", "2026-12-10 03:30:02", "2026-12-10 03:41:19", 184220],
             ["inventory_sync", "inv-2026-12-10", "success", "2026-12-10 04:00:02", "2026-12-10 04:12:30", 18211]]
    rows.sort(key=lambda r: r[3])
    b.csv("runs/runs.csv", ["pipeline", "run_id", "status", "start_time", "end_time", "rows_written"], rows)

    b.jsonl("changes/changes.jsonl", [
        {"ts": "2026-12-08T10:00:00Z", "change_id": "CHG-2225", "type": "config", "service": "inventory_sync",
         "message": "inventory_sync batch size 500 -> 1000", "author": "ravi.k"},
        {"ts": "2026-12-09T14:05:00Z", "change_id": "CHG-2229", "type": "deploy", "service": "dashboard_sales",
         "message": "update chart palette for Sales Overview", "author": "mei.l"},
        {"ts": "2026-12-09T17:42:00Z", "change_id": "CHG-2231", "type": "deploy", "service": "scheduler",
         "message": "Deploy platform-schedules: stagger nightly extract jobs to reduce source DB load", "author": "priya.n"}])

    b.w("config/schedules.yaml",
        "# Nightly schedules, cron in UTC\njobs:\n  extract_orders:\n    cron: \"30 3 * * *\"\n    owner: data-platform\n"
        "  transform_sales:\n    cron: \"0 2 * * *\"\n    owner: analytics-eng\n    depends_on: []\n"
        "  inventory_sync:\n    cron: \"0 4 * * *\"\n    owner: supply-chain\n")
    b.w("config/transform_sales.yaml",
        "name: transform_sales\ninput_table: raw.orders\npartition: business_date = run_date - 1\noutput_table: mart.daily_sales\n"
        "row_count_guard: disabled\nretries: 2\n")
    b.w("config/extract_orders.yaml", "name: extract_orders\nsource: orders_db\ntarget: raw.orders\nbatch_rows: 50000\n")

    b.jsonl("repo/commits.jsonl", [
        commit("2026-12-01 09:00:00", "ravi.k", "inventory_sync: add retry on timeout", [("jobs/inventory_sync.py", "")]),
        commit("2026-12-05 11:30:00", "mei.l", "docs: describe schedule format", [("README.md", "")]),
        commit("2026-12-09 16:55:00", "priya.n", "stagger nightly extract jobs to reduce source DB load",
               [("schedules.yaml", "@@ -3,7 +3,7 @@ jobs:\n   extract_orders:\n-    cron: \"0 1 * * *\"\n+    cron: \"30 3 * * *\"\n     owner: data-platform\n")])])

    b.w("dependencies.yaml",
        "orders_db:\n  downstream: [extract_orders]\nextract_orders:\n  downstream: [raw_orders]\nraw_orders:\n  downstream: [transform_sales]\n"
        "transform_sales:\n  downstream: [mart_daily_sales]\nmart_daily_sales:\n  downstream: [dashboard_sales]\n"
        "inventory_sync:\n  downstream: [dashboard_sales]\n")

    b.csv("metrics/row_counts.csv", ["timestamp", "component", "metric", "value"],
          [[f"2026-12-{d:02d}T02:30:00Z", "mart_daily_sales", "row_count", 172000 + rng.randint(0, 9000)] for d in range(4, 10)]
          + [["2026-12-10T02:30:00Z", "mart_daily_sales", "row_count", 0]])

    b.w("past_incidents/2025-07-empty-mart.md",
        "# Empty mart after late source export\nDate: 2025-07-14\n\nImpact: Sales dashboard showed zero revenue for one day.\n"
        "Root cause: the source export finished after the transform job started, so the transform read an empty partition and reported success.\n"
        "Resolution: added a sensor so the transform waits for the extract, then re-ran the transform for the missed day.\n")
    b.json("past_incidents/2025-11-dashboard-cache.json", {
        "id": "INC-0931", "title": "Dashboard tiles stale because of CDN cache", "date": "2025-11-03",
        "root_cause": "CDN cached API responses for 24 hours", "resolution": "purged cache and lowered TTL"})

    b.expected(
        failure_class="data_pipeline",
        first_affected_component="transform_sales (consumed an empty partition)",
        symptom="Dashboard revenue shows 0 for 2026-12-09; mart_daily_sales row_count check failed",
        root_cause="CHG-2231 / platform-schedules commit moved extract_orders from 01:00 to 03:30 UTC, after transform_sales (02:00). "
                   "The transform read an empty raw.orders partition, wrote 0 rows and still reported success.",
        where="platform-schedules: schedules.yaml, jobs.extract_orders.cron",
        causal_chain=["extract_orders rescheduled to 03:30", "transform_sales ran at 02:00 on empty partition",
                      "mart.daily_sales wrote 0 rows (run status success)", "dashboard revenue tile = 0"],
        key_evidence=["changes/changes.jsonl CHG-2231", "repo/commits.jsonl diff of schedules.yaml", "logs/scheduler.log triggers",
                      "logs/transform_sales.log 0-row warning", "runs/runs.csv rows_written=0"],
        red_herrings=["inventory_sync slow query warning", "CHG-2229 dashboard palette change", "CHG-2225 batch size"],
        recommended_fix="Restore extract_orders cron to 0 1 * * * or make transform_sales depend on extract_orders completion; "
                        "rerun transform_sales for 2026-12-09; enable row_count_guard.")
