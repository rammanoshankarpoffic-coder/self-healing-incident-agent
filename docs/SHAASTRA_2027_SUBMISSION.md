# IncidentIQ — SHAASTRA 2027 Hackathon Submission

## 1. Problem Statement & Solution
Modern SRE teams lose critical MTTR correlating fragmented alerts, logs, schemas, and deployment changes—while naive LLM agents hallucinate quotes, confuse downstream symptoms with root causes, or risk unsafe autonomous mutations.

**IncidentIQ** is a read-only, evidence-grounded incident intelligence platform that:
- Automatically discovers and inspects bundle evidence (`metrics`, `meta`, `config`, `logs`, `changes`, `dependencies`).
- Evaluates competing hypotheses with explicit supporting and refuting evidence IDs.
- Independently verifies every causal claim against verbatim ledger quotes (`src/agent/verify.py`).
- Enforces human-in-the-loop approval (`pending_human_decision`, `NOT APPLIED`).
- Presents findings in unified 22-section HTML/Markdown reports and a real-time web platform (`src/web/`).

## 2. Verified Application Screenshots (Captured via Headless Edge)
- **Overview Dashboard:** `presentation/assets/ui_overview.png`
- **Evidence Explorer & Coverage:** `presentation/assets/ui_evidence.png`
- **Timeline & Causal Dependency Graph:** `presentation/assets/ui_graph.png`
- **Unified Report Viewer:** `presentation/assets/ui_reports.png`

## 3. Verified Benchmark Results (`verification/antigravity_improved_04/benchmark_results.json`)
| Incident Bundle | Validation | First Component | Coverage | Hyps w/ Ev | Verification | Wall Clock |
|---|---|---|---|---|---|---|
| `BENCH-HARD-001` | Pass | `reconcile_ledger` | 69% | 3/3 (100%) | `verified_with_caveats` (9/9) | 105.66s |
| `inc_001_extract_schedule_shift` | Pass | `inventory_sync` | 65% | 4/4 (100%) | `verified_with_caveats` | 318.06s |
| `inc_002_payments_schema_rename` | Pass | `fx_rates_cache` | 71% | 4/4 (100%) | `verified_with_caveats` | 111.44s |
| `inc_005_service_account_403` | Pass | `ingest_events` | 54% | 4/4 (100%) | `verified_with_caveats` | 172.16s |

## 4. Known Limitations & Future Scope
- **Component Attribution:** In `inc_001` and `inc_002`, the root-cause prose is accurate, while `first_affected_component` occasionally selects a sibling/downstream component.
- **Authentication:** Local `ThreadingHTTPServer` binds to `127.0.0.1` with no built-in user auth; deploy behind a reverse proxy for multi-user environments.
- **Future Scope:** Live connector plugins (Datadog, BigQuery, CloudWatch) and `python-pptx` deck auto-generation.
