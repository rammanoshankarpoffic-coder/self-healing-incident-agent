# IncidentIQ Release Notes — v4.0.0 (Phase 4–7)

## Highlights
- **Tool-Call Pre-Validation & Recovery (`src/agent/orchestrator.py`):** Pre-validates tool arguments against JSON schemas, suppresses duplicate invalid calls, and feeds validation errors back into `plan_calls()`.
- **Auto-Discovery & Coverage Tracking:** Automatically inspects `metrics/`, `meta/`, and `config/` files and reports `coverage_ratio` + `skipped_files` reasons.
- **9-Check Independent Verifier (`src/agent/verify.py`):** Challenges direct quote grounding, timeline order, hypothesis resolution, source independence, and evidence coverage.
- **Independent Output Validator (`src/safety/validator.py`):** Verifies schema validity, human-gate invariants, evidence ID integrity, HTML/Markdown consistency, and secret redaction.
- **IncidentIQ Web Platform (`src/web/`):** Zero-dependency HTTP/SSE server and 10-view responsive SPA with light/dark themes, interactive SVG causal graph, and safe Human Decision Audit Gate (`src/web/decisions.py`) recording `approve` / `reject` / `request_more_investigation` in `human_decisions.json` while keeping `ApprovalPackage.status == "pending_human_decision"` and `applied_status == "NOT APPLIED"`.
- **Post-RCA Component Refinement (`src/agent/orchestrator.py`):** `_refine_first_affected_component()` updates `first_affected_component` from grounded post-investigation RCA instead of keeping noisy initial triage guesses.

## Submission Readiness Checklist
- [x] `py_compile` passes on all modified and new Python modules.
- [x] Full `pytest tests/ -v` passes (`219 passed, 1 skipped`, including headless Edge browser UI test and Phase 5 hardening tests).
- [x] Multi-incident benchmark (`scripts/run_benchmark.py`) passes `4/4` output validations.
- [x] `.env` and private benchmark inputs excluded from Git (`git status` reviewed; no commits/pushes made without authorization).
