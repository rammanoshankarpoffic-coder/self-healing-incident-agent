# IncidentIQ — System Architecture

## 1. End-to-End Investigation Lifecycle

```mermaid
flowchart LR
    A[Incident Bundle] --> B[Observe & Detect]
    B --> C[Auto-Discover & Inspect Priority Files]
    C --> D[Playbook Hypothesis Generation]
    D --> E[Tool Pre-Validation & Read-Only Execution]
    E --> F[Cross-Source Correlation & RCA]
    F --> G[9-Check Independent Verifier]
    G --> H[Advisory Remediation NOT APPLIED]
    H --> I[Assemble ApprovalPackage]
    I --> J[Output Validator & HTML/MD Renderers]
    J --> K[IncidentIQ Web UI & SSE Stream]
```

## 2. Core Components
- **Orchestrator (`src/agent/orchestrator.py`):** Manages the iterative investigation loop, `_validate_tool_args()` pre-execution schema checks, `State.invalid_calls` suppression, `_auto_inspect_priority_files()` coverage, and `event_callback` SSE streaming.
- **Task-Based Model Router (`src/agent/llm.py`):** Routes `reasoning` tasks to `LLM_REASONING_MODEL` and `structured` tasks to `LLM_STRUCTURED_MODEL`, with deduplicated `LLM_FALLBACK_MODELS`, 90s HTTP timeout, jittered exponential backoff, and auth-error fast-fail.
- **Independent Verifier (`src/agent/verify.py`):** Evaluates 9 checks (`direct_evidence_support`, `symptom_vs_cause_distinct`, `timeline_chronological_order`, `upstream_cause_not_downstream_symptom`, `hypothesis_resolution`, `independent_sources`, `missing_evidence_disclosed`, `evidence_coverage_adequate`, `no_unaddressed_contradictions`). Failed verification caps confidence at `0.45`.
- **Advisory Remediation (`src/agent/recommend.py`):** Generates multi-tier remediation (`immediate_mitigation`, `permanent_fix`, `preventive_controls`, `monitoring_improvements`, `regression_tests`, `rollback_strategy`, `verification_procedure`) strictly marked `NOT APPLIED`.
- **Safety & Output Validation (`src/safety/`):** `PathGuard` blocks traversal and `expected_answer.json`; `sanitize.py` masks secrets/PII and isolates prompt injections; `ledger.py` verifies verbatim quotes; `validator.py` checks `package.json`, `report.html`, and `report.md` consistency.
- **IncidentIQ Web Platform (`src/web/`):** Zero-dependency `ThreadingHTTPServer` + SSE live event stream + 10-view responsive SPA (`index.html`, `styles.css`, `app.js`), plus a safe human decision audit log (`src/web/decisions.py`, `POST /api/investigations/<id>/decision` -> `human_decisions.json`) that records `approve`, `reject`, and `request_more_investigation` decisions without mutating `ApprovalPackage.status` or applying any remediation.
