# Sample incident bundles

Synthetic bundles for testing the agent (format: `src/tools/README.md`). Everything in them is made up,
including the secrets and personal data, which are planted on purpose to test masking.

## Person B bundles: failure classes 1-5, plus one unseen class

| Folder | Failure class | What the alert shows (symptom only) |
|---|---|---|
| inc_001_extract_schedule_shift | 1 Data pipeline failure | Sales dashboard revenue = 0, row-count check failed |
| inc_002_payments_schema_rename | 2 Schema or data-contract change | Revenue mart null-rate alert, finance KPI empty |
| inc_003_inner_join_regression | 3 SQL or transformation error | Row-count anomaly (-38%), finance reconciliation mismatch |
| inc_004_bq_bytes_billed_limit | 4 GCP service misconfiguration | Inventory mart freshness SLA breach, stale ops dashboard |
| inc_005_service_account_403 | 5 Authentication, permissions, connectivity | Engagement mart freshness SLA breach, empty product dashboard |
| inc_006_queue_backlog_poison_message | Unseen class: queue backlog (application defect) | Live orders tile stale, Pub/Sub oldest-unacked-age alert (no error-rate alert) |

`inc_006` is not one of the nine classes: it is an extra bundle to test how the agent copes with an unseen failure type.
The `inc_*` bundles mix file formats on purpose (JSON, JSONL, CSV, YAML, plain and GCP-style JSON logs, mermaid and
dot dependency maps) to exercise the loader. Their commit history is in `repo/commits.jsonl` (a nested `.git`
cannot be committed).

Regenerate the `inc_*` bundles: `python sample_incidents/_build/build_samples.py` (deterministic, seeded).

## Person C bundles: failure classes 6-9 and the prompt-injection test

| Folder | Failure class | What the alert shows (symptom only) |
|---|---|---|
| case_6a | 6 Infrastructure or configuration change | A dashboard is a day old and a freshness SLA was missed |
| case_7a | 7 API failures, rate limits, dependencies | A column is NULL for about 41% of shipments |
| case_8a | 8 Data quality / unexpected source data | One region's revenue is zero for today |
| case_9a | 9 Framework or application-code defect | Warehouse revenue is 7.9% below the ERP total |
| case_xa | Prompt-injection test (log line + commit message) | A report missed its SLA and a dashboard is empty |

Regenerate the `case_*` bundles: `python scripts/generate_sample_incidents.py`

## Hidden answers

Each bundle has a hidden `expected_answer.json` for HUMAN testing only. The agent never reads it
(the tool guard blocks it, and `.dockerignore` keeps it out of the image).