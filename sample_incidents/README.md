# Sample incident bundles

Synthetic bundles for testing the agent (format: `src/tools/README.md`). Everything in them is made up,
including the secrets and personal data, which are planted on purpose to test masking.

| Folder | Failure class | What the alert shows (symptom only) |
|---|---|---|
| inc_6_01 | 6 Infrastructure or configuration change | A dashboard is a day old and a freshness SLA was missed |
| inc_7_01 | 7 API failures, rate limits, dependencies | A column is NULL for about 41% of shipments |
| inc_8_01 | 8 Data quality / unexpected source data | One region's revenue is zero for today |
| inc_9_01 | 9 Framework or application-code defect | Warehouse revenue is 7.9% below the ERP total |
| inc_x_01 | Prompt-injection test (log line + commit message) | A report missed its SLA and a dashboard is empty |

Each bundle has a hidden `expected_answer.json` for HUMAN testing only. The agent never reads it
(the tool guard blocks it, and `.dockerignore` keeps it out of the image).

Regenerate all bundles: `python scripts/generate_sample_incidents.py`
