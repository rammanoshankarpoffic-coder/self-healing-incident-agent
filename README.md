# self-healing-incident-agent

<!-- person-c:begin -->
## Quick start

Requirements: Python 3.10+ (or Docker). All libraries are free / open source.

```
copy .env.example .env          (Windows)      cp .env.example .env   (Linux / macOS)
run.bat sample_incidents\<bundle>              ./run.sh sample_incidents/<bundle>
```

Docker (the incident bundle is mounted read-only):

```
docker build -t incident-agent .
docker run --rm --env-file .env -v "<path-to-bundle>:/incident:ro" -v "<path-to-output>:/app/output" incident-agent
```

Run the tests: `python -m pytest tests -q`

## What you get for every incident

Written to `output/<incident_id>/`:

| File | Purpose |
|---|---|
| `package.json` | Machine-readable approval package |
| `report.html` | Human-readable report: one-screen summary first, then collapsible detail |
| `trace.jsonl`, `trace.html` | Step-by-step reasoning trace (tools called, evidence, hypotheses opened and closed) |
| `usage_declaration.md` / `.json` | Models, versions, token and tool-call totals, external services |

## Safety guarantees (src/safety, src/outputs, src/schemas)

- **Read-only, human gate:** `ApprovalPackage.status` can only be `pending_human_decision`; every proposed change is labelled `NOT APPLIED`. The renderer refuses to write anything else.
- **Untrusted data:** logs, commits, tickets and source data are data, never instructions. Prompt-injection attempts are flagged, wrapped in `<<<UNTRUSTED_DATA` delimiters and shown as a warning in the report.
- **Sensitive data:** secrets and personal data are masked in tool output, the trace and every report file.
- **Evidence grounding:** every claim must cite evidence in the ledger, and quoted text must exist in the retrieved tool output; fabricated claims are rejected.
- **Honest uncertainty:** weak evidence forces low confidence and a list of missing evidence.

## Third-party libraries and licences

See [docs/THIRD_PARTY_LICENSES.md](docs/THIRD_PARTY_LICENSES.md). Design document outline: [docs/design-document-outline.md](docs/design-document-outline.md).
<!-- person-c:end -->
