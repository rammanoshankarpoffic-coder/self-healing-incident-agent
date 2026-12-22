"""Class 3 - SQL / transformation error: LEFT JOIN changed to INNER JOIN drops guest-checkout orders."""
import random

from common import Bundle, Log, commit

OLD_SQL = """select o.order_id, o.order_date, o.total_amount, c.segment
from stg_orders o
left join stg_customers c on o.customer_id = c.customer_id
where o.status = 'PAID'
"""
NEW_SQL = OLD_SQL.replace("left join", "inner join")


def build():
    rng = random.Random(1003)
    b = Bundle("inc_003_inner_join_regression")
    b.w("meta.yaml", "incident_id: INC-SAMPLE-003\nplatform: retail-analytics (dbt on BigQuery)\nreported_at: 2026-12-10T09:15:00Z\n")

    b.csv("alerts/alerts.csv", ["alert_id", "time", "severity", "service", "message"], [
        ["a-3003", "2026-12-10T01:40:00Z", "WARNING", "ingest_customers", "customers file arrived 12 minutes late"],
        ["a-3001", "2026-12-10T06:40:00Z", "WARNING", "mart_daily_sales", "row_count anomaly: 62015 vs 7-day avg 99870 (-37.9%)"],
        ["a-3002", "2026-12-10T09:10:00Z", "ERROR", "finance_report", "reconciliation mismatch: report revenue 1.21M vs payment gateway 1.95M (-37.9%)"]])

    stg = Log("stg_orders")
    stg.add("2026-12-10 02:20:10", "INFO", "staged 100231 orders for business_date=2026-12-09")
    stg.add("2026-12-10 02:20:11", "INFO", "orders with NULL customer_id (guest checkout): 38216")
    stg.add("2026-12-09 02:20:10", "INFO", "staged 99874 orders for business_date=2026-12-08")
    stg.add("2026-12-09 02:20:11", "INFO", "orders with NULL customer_id (guest checkout): 38002")
    stg.noise(rng, "2026-12-09 00:00:00", "2026-12-10 08:00:00", 25)
    b.log("logs/stg_orders.log", stg)

    dm = Log("daily_sales_model", "colon")
    dm.add("2026-12-09 02:30:05", "INFO", "model daily_sales: rows_in=99874 rows_out=99874")
    dm.add("2026-12-10 02:30:05", "INFO", "model daily_sales: rows_in=100231 rows_out=62015")
    dm.add("2026-12-10 02:30:06", "INFO", "run complete status=success")
    dm.noise(rng, "2026-12-09 00:00:00", "2026-12-10 08:00:00", 20)
    b.log("logs/daily_sales_model.log", dm)

    ing = Log("ingest_orders", "json")
    ing.add("2026-12-10 01:00:30", "INFO", "extracted 100231 orders (batch_size=2000)")
    ing.add("2026-12-09 01:00:30", "INFO", "extracted 99874 orders (batch_size=1000)")
    ing.noise(rng, "2026-12-09 00:00:00", "2026-12-10 08:00:00", 20)
    b.log("logs/ingest_orders.log", ing)

    cust = Log("ingest_customers")
    cust.add("2026-12-10 01:40:00", "WARNING", "customers export arrived late (12 min); proceeding")
    cust.add("2026-12-10 01:55:12", "INFO", "loaded 412880 customers")
    cust.noise(rng, "2026-12-09 00:00:00", "2026-12-10 08:00:00", 12)
    b.log("logs/ingest_customers.log", cust)

    b.jsonl("runs/runs.jsonl", [
        {"pipeline": "daily_sales_model", "run_id": f"dm-12{d:02d}", "state": "success", "start_time": f"2026-12-{d:02d}T02:30:05Z",
         "rows_written": rows} for d, rows in ((4, 99120), (5, 98544), (6, 101003), (7, 100877), (8, 99874 - 0), (9, 99874), (10, 62015))])

    b.csv("changes/changes.csv", ["time", "id", "type", "service", "message", "author"], [
        ["2026-12-09T11:00:00Z", "CHG-4102", "config", "ingest_orders", "ingest_orders batch_size 1000 -> 2000", "ravi.k"],
        ["2026-12-09T16:30:00Z", "CHG-4108", "deploy", "daily_sales_model", "Deploy analytics-dbt: drop rows with null customer in daily_sales", "mei.l"]])

    b.w("repo/files/models/daily_sales.sql", NEW_SQL)
    b.jsonl("repo/commits.jsonl", [
        commit("2026-12-02 10:00:00", "anita.s", "add segment column to daily_sales", [("models/daily_sales.sql", "")]),
        commit("2026-12-09 16:10:00", "mei.l", "fix: remove null customer rows from daily_sales report",
               [("models/daily_sales.sql",
                 "@@ -1,4 +1,4 @@\n select o.order_id, o.order_date, o.total_amount, c.segment\n from stg_orders o\n"
                 "-left join stg_customers c on o.customer_id = c.customer_id\n+inner join stg_customers c on o.customer_id = c.customer_id\n"
                 " where o.status = 'PAID'\n")])])

    b.w("config/dbt_project.yml", "name: analytics_dbt\nversion: 1.4.0\nmodels:\n  analytics_dbt:\n    daily_sales:\n      materialized: table\n")
    b.w("dependencies.mmd",
        "graph LR\n  ingest_orders --> stg_orders\n  ingest_customers --> stg_customers\n  stg_orders --> daily_sales_model\n"
        "  stg_customers --> daily_sales_model\n  daily_sales_model --> mart_daily_sales\n  mart_daily_sales --> finance_report\n")

    b.csv("metrics/row_counts.csv", ["timestamp", "component", "metric", "value"],
          [[f"2026-12-{d:02d}T03:00:00Z", "mart_daily_sales", "row_count", v] for d, v in
           ((4, 99120), (5, 98544), (6, 101003), (7, 100877), (8, 99874), (9, 99874), (10, 62015))])

    b.w("past_incidents/2025-06-filter-change.md",
        "# Row count drop after filter change\nDate: 2025-06-03\n\nRoot cause: a WHERE clause added to a model silently removed a valid category of rows.\n"
        "Resolution: reverted the predicate and added a row-count regression test comparing rows_in to rows_out.\n")
    b.json("past_incidents/2025-10-join-fanout.json", {
        "id": "INC-0902", "title": "Duplicate revenue after join fan-out", "date": "2025-10-12",
        "root_cause": "customer dimension had duplicate keys", "resolution": "deduplicated dimension and added unique test"})

    b.expected(
        failure_class="sql_or_transformation",
        first_affected_component="daily_sales_model",
        symptom="mart_daily_sales row count dropped ~38%; finance report revenue 1.21M vs gateway 1.95M",
        root_cause="Commit 'remove null customer rows from daily_sales report' (CHG-4108) changed LEFT JOIN stg_customers to INNER JOIN in "
                   "models/daily_sales.sql, dropping ~38k guest-checkout orders with NULL customer_id.",
        where="analytics-dbt: models/daily_sales.sql (join to stg_customers)",
        causal_chain=["LEFT JOIN -> INNER JOIN", "guest-checkout orders (NULL customer_id) filtered out", "rows_out 62015 vs rows_in 100231",
                      "mart row count anomaly", "finance reconciliation mismatch"],
        key_evidence=["repo/commits.jsonl diff", "logs/daily_sales_model.log rows_in vs rows_out", "logs/stg_orders.log NULL customer_id count",
                      "metrics/row_counts.csv", "changes/changes.csv CHG-4108"],
        red_herrings=["CHG-4102 batch_size change (rows_in unchanged)", "late customers file warning"],
        recommended_fix="Revert to LEFT JOIN (handle NULL segment with coalesce), add a rows_in vs rows_out test, rerun daily_sales for 2026-12-09.")
