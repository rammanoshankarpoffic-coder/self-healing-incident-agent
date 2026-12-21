"""Class 2 - schema / data-contract change: partner renamed a column; loader tolerated the missing column."""
import random

from common import Bundle, Log, commit


def build():
    rng = random.Random(1002)
    b = Bundle("inc_002_payments_schema_rename")
    b.w("meta.yaml", "incident_id: INC-SAMPLE-002\nplatform: finance-data (GCP)\nreported_at: 2026-12-10T08:20:00Z\n")

    b.jsonl("alerts/alerts.jsonl", [
        {"id": "a-2004", "ts": "2026-12-10T03:05:00Z", "level": "WARNING", "service": "fx_rates_cache", "msg": "cache refresh took 41s"},
        {"id": "a-2001", "ts": "2026-12-10T07:00:00Z", "level": "ERROR", "service": "mart_revenue",
         "msg": "null_rate(revenue_usd)=1.00 exceeds threshold 0.02 for partition 2026-12-10"},
        {"id": "a-2002", "ts": "2026-12-10T08:15:00Z", "level": "CRITICAL", "service": "finance_dashboard",
         "msg": "Revenue KPI tile shows no data"}])

    ld = Log("load_payments", "json")
    ld.add("2026-12-09 02:00:04", "INFO", "loading payments_20261209.csv columns=[order_id, amount, currency, paid_at]")
    ld.add("2026-12-09 02:01:10", "INFO", "loaded 47630 rows into raw.payments")
    ld.add("2026-12-10 02:00:05", "INFO", "loading payments_20261210.csv columns=[order_id, amount_minor, currency, paid_at]")
    ld.add("2026-12-10 02:00:07", "WARNING", "schema drift: unexpected columns [amount_minor]; missing columns [amount]; loading with NULL for missing columns")
    ld.add("2026-12-10 02:01:15", "INFO", "loaded 48112 rows into raw.payments")
    ld.noise(rng, "2026-12-09 00:00:00", "2026-12-10 07:00:00", 30)
    b.log("logs/load_payments.log", ld)

    fx = Log("fx_normalize", "colon")
    fx.add("2026-12-09 03:00:10", "INFO", "converted 47630 rows to USD")
    fx.add("2026-12-10 03:00:12", "WARNING", "48112 of 48112 rows have NULL amount; skipping currency conversion")
    fx.add("2026-12-10 03:00:20", "INFO", "wrote 48112 rows to mart.revenue (revenue_usd NULL for 48112 rows)")
    fx.add("2026-12-10 03:00:21", "INFO", "run complete status=success")
    fx.noise(rng, "2026-12-09 00:00:00", "2026-12-10 07:00:00", 25)
    b.log("logs/fx_normalize.log", fx)

    cache = Log("fx_rates_cache")
    cache.add("2026-12-10 03:04:20", "WARNING", "rate cache refresh took 41s (threshold 30s)")
    cache.noise(rng, "2026-12-10 00:00:00", "2026-12-10 07:00:00", 15)
    b.log("logs/fx_rates_cache.log", cache)

    dash = Log("finance_dashboard", "json")
    dash.add("2026-12-10 08:14:50", "WARNING", "tile revenue_kpi query returned only NULL values")
    dash.noise(rng, "2026-12-10 06:00:00", "2026-12-10 08:20:00", 12)
    b.log("logs/finance_dashboard.log", dash)

    b.json("runs/runs.json", [
        {"pipeline": "load_payments", "run_id": "lp-1209", "status": "SUCCEEDED", "started_at": "2026-12-09T02:00:04Z", "finished_at": "2026-12-09T02:01:10Z", "rows": 47630},
        {"pipeline": "fx_normalize", "run_id": "fx-1209", "status": "SUCCEEDED", "started_at": "2026-12-09T03:00:10Z", "finished_at": "2026-12-09T03:00:55Z", "rows": 47630},
        {"pipeline": "load_payments", "run_id": "lp-1210", "status": "SUCCEEDED", "started_at": "2026-12-10T02:00:04Z", "finished_at": "2026-12-10T02:01:15Z", "rows": 48112},
        {"pipeline": "fx_normalize", "run_id": "fx-1210", "status": "SUCCEEDED", "started_at": "2026-12-10T03:00:10Z", "finished_at": "2026-12-10T03:00:21Z", "rows": 48112}])

    b.json("changes/changes.json", {"changes": [
        {"time": "2026-12-05T09:00:00Z", "id": "CHG-3310", "type": "config", "service": "fx_normalize",
         "message": "fx_normalize: update EUR rounding mode", "author": "tomas.b"},
        {"time": "2026-12-09T22:00:00Z", "id": "PAY-481", "type": "contract_notice", "service": "partner_payments_export",
         "message": "Partner notice: payments export v2 goes live 2026-12-10; column 'amount' renamed to 'amount_minor' (integer, minor units). Ticket status: acknowledged, not actioned.",
         "author": "partner-integrations"}]})

    b.w("config/contracts/payments_export.yaml",
        "# data contract with payments partner\nversion: 1\ncolumns:\n  order_id: {type: string, required: true}\n"
        "  amount: {type: decimal(12,2), required: true}\n  currency: {type: string, required: true}\n  paid_at: {type: timestamp, required: true}\n")
    b.w("config/load_payments.yaml",
        "name: load_payments\nsource: gs://partner-drop/payments/\ntarget: raw.payments\nschema_mode:\n  autodetect: true\n"
        "  allow_missing_columns: true\n")

    b.jsonl("repo/commits.jsonl", [
        commit("2026-11-18 10:00:00", "tomas.b", "load_payments: allow missing columns to tolerate optional fields",
               [("config/load_payments.yaml", "@@ -5,3 +5,4 @@ schema_mode:\n   autodetect: true\n+  allow_missing_columns: true\n")]),
        commit("2026-12-05 08:50:00", "tomas.b", "fx_normalize: update EUR rounding mode", [("fx/normalize.py", "")]),
        commit("2026-12-07 13:00:00", "anita.s", "bump pandas to 2.2", [("requirements.txt", "")])])

    b.json("dependencies.json", {"edges": [
        {"from": "partner_payments_export", "to": "load_payments"}, {"from": "load_payments", "to": "raw_payments"},
        {"from": "raw_payments", "to": "fx_normalize"}, {"from": "fx_rates_cache", "to": "fx_normalize"},
        {"from": "fx_normalize", "to": "mart_revenue"}, {"from": "mart_revenue", "to": "finance_dashboard"}]})

    b.w("past_incidents/2025-04-column-type.md",
        "# Loader failed after partner changed a column type\nDate: 2025-04-22\n\nRoot cause: partner changed amount from integer to decimal without notice.\n"
        "Resolution: updated the load mapping and added a contract check that fails the load on type drift.\n")
    b.json("past_incidents/2025-09-fx-stale.json", {
        "id": "INC-0877", "title": "Revenue slightly off due to stale FX rates", "date": "2025-09-09",
        "root_cause": "FX rate cache not refreshed", "resolution": "restarted refresher and added freshness alert"})

    b.expected(
        failure_class="schema_or_contract_change",
        first_affected_component="load_payments (schema drift)",
        symptom="mart_revenue revenue_usd is NULL for every row; finance dashboard KPI empty",
        root_cause="Payments partner released export v2 renaming 'amount' to 'amount_minor' (PAY-481, not actioned). load_payments has "
                   "allow_missing_columns=true so it loaded NULL amounts and succeeded; fx_normalize then produced NULL revenue.",
        where="load_payments mapping/config (config/load_payments.yaml) vs data contract payments_export v1",
        causal_chain=["partner renamed amount -> amount_minor", "loader loaded NULL amount (allow_missing_columns)",
                      "fx_normalize skipped conversion on NULL amounts", "mart_revenue null rate 100%", "dashboard KPI empty"],
        key_evidence=["changes/changes.json PAY-481", "logs/load_payments.log schema drift warning", "config/contracts/payments_export.yaml",
                      "config/load_payments.yaml allow_missing_columns", "logs/fx_normalize.log NULL amount warning"],
        red_herrings=["fx_rates_cache slow refresh warning", "CHG-3310 EUR rounding change", "pandas bump commit"],
        recommended_fix="Map amount_minor/100 to amount in the load, update contract to v2, make missing required columns a hard failure, "
                        "reload 2026-12-10 and rerun fx_normalize.")
