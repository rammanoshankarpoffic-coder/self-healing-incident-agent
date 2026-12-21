# Synthetic sample incidents (failure classes 1-5)

Realistic, fully synthetic bundles for developing and testing the agent. In each one the alert fires on a
symptom **downstream** of the real cause, and there are red herrings (unrelated warnings, unrelated changes).
Format: see `src/tools/README.md`. All dates are 2026-12-09/10 (UTC).

| Bundle | Class | Alert that fires (symptom) |
|---|---|---|
| `inc_001_extract_schedule_shift` | 1 Data pipeline failure | Sales dashboard revenue = 0, row-count check failed |
| `inc_002_payments_schema_rename` | 2 Schema / data-contract change | Revenue mart null-rate alert, finance KPI empty |
| `inc_003_inner_join_regression` | 3 SQL / transformation error | Row-count anomaly (-38%), finance reconciliation mismatch |
| `inc_004_bq_bytes_billed_limit` | 4 GCP service misconfiguration | Inventory mart freshness SLA breach, stale ops dashboard |
| `inc_005_service_account_403` | 5 Auth / permissions / connectivity | Engagement mart freshness SLA breach, empty product dashboard |

Each bundle mixes file formats on purpose (JSON, JSONL, CSV, YAML, plain and GCP-style JSON logs, mermaid
dependency map) to exercise the loader. `repo/commits.jsonl` holds the commit history with diffs (a nested `.git`
cannot be committed).

## expected_answer.json (human testing only)

Every bundle contains a hidden `expected_answer.json` (root cause, where, causal chain, key evidence, red herrings,
recommended fix). **The agent and the tools must never read it**: the path guard blocks it, `read_file` listings
hide it, and `tests/tools/test_tools_samples.py` checks that nothing leaks. Open it yourself to grade a run.

## Regenerating

```
python sample_incidents/_build/build_samples.py
```

The generator is deterministic (seeded); `tests/tools/test_tools_samples.py` checks that regenerating gives
byte-identical files. Edit a scenario in `sample_incidents/_build/s1.py` ... `s5.py`, regenerate, commit.
All credentials, tokens, e-mail addresses and project names in the bundles are fake.
