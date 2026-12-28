# self-healing-incident-agent

## Overview

The Self-Healing Incident Agent is an AI-powered incident investigation system that analyzes software and infrastructure incidents, gathers evidence, identifies potential root causes, and generates actionable remediation proposals.

It uses AI agents and structured tools to investigate incidents while maintaining strict safety controls. No changes are automatically applied to production systems. Every proposed remediation requires human approval.

## Overview

The Self-Healing Incident Agent is an AI-powered system that investigates software and infrastructure incidents, gathers evidence, identifies potential root causes, and generates remediation proposals.

It follows strict safety controls: no changes are automatically applied to production systems, and every proposed remediation requires human approval.

<!-- person-c:begin -->

## Quick start

Requirements: Python 3.10+ (or Docker).

**Windows:**

```bash
copy .env.example .env
run.bat sample_incidents\inc_001
```

**Linux / macOS:**

```bash
cp .env.example .env
./run.sh sample_incidents/inc_001
```

**Run the tests:**

```bash
python -m pytest tests -q
```

**Run with Docker:**

The incident bundle is mounted read-only.

```bash
docker build -t incident-agent .
docker run --rm --env-file .env -v "<path-to-bundle>:/incident:ro" -v "<path-to-output>:/app/output" incident-agent
```

Run the tests: `python -m pytest tests -q`

## Run the agent directly

Run an incident bundle using Python:

```bash
python -m src.agent --incident sample_incidents/inc_001 --out output
```

Replace `inc_001` with the incident bundle you want to analyze.

The agent generates an approval package, HTML report, execution trace, and usage declaration inside the output directory.

Run an incident bundle using Python:

```bash
python -m src.agent --incident sample_incidents/inc_001 --out output
```

Replace `inc_001` with the incident bundle you want to analyze.

The agent generates an approval package, HTML report, execution trace, and usage declaration inside the output directory.

## What you get for every incident

Written to `output/<incident_id>/`:

| File                             | Purpose                                                                             |
| -------------------------------- | ----------------------------------------------------------------------------------- |
| `package.json`                   | Machine-readable approval package                                                   |
| `report.html`                    | Human-readable report: one-screen summary first, then collapsible detail            |
| `trace.jsonl`, `trace.html`      | Step-by-step reasoning trace (tools called, evidence, hypotheses opened and closed) |
| `usage_declaration.md` / `.json` | Models, versions, token and tool-call totals, external services                     |

## How it works

The agent follows a read-only investigation workflow:

1. **Observe and detect:** Loads the incident bundle, collects available alerts, groups related alerts, and identifies the incident symptoms and severity.
2. **Hypothesize:** Selects relevant YAML playbooks based on matching signals and creates possible root-cause hypotheses. A generic fallback playbook is always included.
3. **Investigate:** Uses registered read-only tools to collect evidence from logs, changes, run history, timelines, dependencies, and files.
4. **Diagnose:** Compares evidence against the hypotheses and builds an evidence-supported causal chain.
5. **Loop back:** If evidence is insufficient, confidence is low, or verification fails, the agent can request further investigation within configured limits.
6. **Generate outputs:** Saves the diagnosis, evidence, timeline, investigation trace, and usage information.

Every causal claim must reference evidence IDs and supporting text. Evidence is checked before the diagnosis is finalized.

The current orchestrator supports up to 3 investigation rounds, up to 4 planned tool calls per round, and a 15-minute time budget.

## Known limits

- **Read-only scope:** The current Level 1 agent investigates incidents and produces recommendations. It does not automatically modify production systems or apply fixes.
- **Pattern-based protection:** Sensitive-data masking and prompt-injection detection rely on patterns. Unrecognized formats or novel wording may not be detected.
- **Confidence limitations:** Confidence scores are heuristic indicators, not statistically calibrated probabilities.
- **Evidence availability:** Diagnosis quality depends on the incident bundle, available tools, and retrieved evidence. Missing logs or configuration details can limit root-cause identification.
- **Playbook coverage:** The agent uses nine specific failure-class playbooks and a generic fallback. Unrecognized failure patterns may require additional playbooks.
- **LLM dependency:** Model availability, response quality, and valid JSON output can affect investigation results.

## Level 2 plan

Level 2 is a planned extension. The following capabilities are not part of the current Level 1 implementation:

- Introduce a controlled remediation workflow for approved fixes.
- Require explicit human approval before any remediation action.
- Add policy checks, pre-execution validation, and safety restrictions for proposed changes.
- Support dry-run execution and verification after approved remediation.
- Add rollback planning and detailed audit records for remediation actions.
- Expand playbook coverage and improve evidence collection and confidence evaluation.

The core principle remains unchanged: **no production change should happen without explicit human authorization.**

## Documentation

Additional project documentation:

- [Design Document](docs/design-document.pdf) — Architecture, investigation framework, tools, and safety design.
- [Design Document Outline](docs/design-document-outline.md) — Design document structure and technical outline.
- [Third-Party Licences](docs/THIRD_PARTY_LICENSES.md) — Third-party libraries and licence information.
- [Tools Documentation](src/tools/README.md) — Tool descriptions, usage, and argument details.

## Safety guarantees (src/safety, src/outputs, src/schemas)

- **Read-only, human gate:** `ApprovalPackage.status` can only be `pending_human_decision`; every proposed change is labelled `NOT APPLIED`. The renderer refuses to write anything else.
- **Untrusted data:** logs, commits, tickets and source data are data, never instructions. Prompt-injection attempts are flagged, wrapped in `<<<UNTRUSTED_DATA` delimiters and shown as a warning in the report.
- **Sensitive data:** secrets and personal data are masked in tool output, the trace and every report file.
- **Evidence grounding:** every claim must cite evidence in the ledger, and quoted text must exist in the retrieved tool output; fabricated claims are rejected.
- **Honest uncertainty:** weak evidence forces low confidence and a list of missing evidence.

## Third-party libraries and licences

See [docs/THIRD_PARTY_LICENSES.md](docs/THIRD_PARTY_LICENSES.md). Design document outline: [docs/design-document-outline.md](docs/design-document-outline.md).

## Fake secrets in tests and sample incidents

Every secret-looking string in `tests/` and `sample_incidents/` (API keys, passwords, connection strings,
emails, phone numbers) is FAKE. They are planted on purpose to test masking, and most tests assemble them at
run time. If a scanner such as GitGuardian flags them, they can be ignored (see `.gitguardian.yaml`).

## Sample incidents

`sample_incidents/inc_001..inc_005` are Person B's incidents (failure classes 1 to 5). `case_6a`, `case_7a`,
`case_8a`, `case_9a` and `case_xa` are Person C's (classes 6 to 9 and a prompt-injection test). Each has a hidden
`expected_answer.json` that the agent can never read. Regenerate Person C's with
`python scripts/generate_sample_incidents.py`.

## Getting an API key (free)

The agent calls Google Gemini by default.

1. Create a free key at https://aistudio.google.com/apikey (sign in with a Google account, then "Create API key").
2. Copy the template: `copy .env.example .env` (Windows) or `cp .env.example .env` (Linux / macOS).
3. Open `.env` and paste the key after `GEMINI_API_KEY=` (no quotes, no spaces).

`.env` is git-ignored, so the key is never committed. Never paste a key into an issue, a pull request or a chat.
Tool results are passed through the sanitizer (secrets and personal data masked) before they reach the model.

No key, or no internet? Set `LLM_PROVIDER=ollama` in `.env` to use a local model instead (install Ollama and run
`ollama pull llama3.1:8b` first). Then nothing leaves your machine. The model, seed and fallback models used for the tested runs
are already set in `.env.example`; the model that actually answered and the seed are recorded in `usage_declaration.md`.

<!-- person-c:end -->
## Level 2: Recommendation stage (advice only)

After the root cause is diagnosed and verified, the agent makes one more model call that proposes a remediation. It is advice only: nothing is applied, committed or changed.

Each package now has a `recommendation` with:
- `action_type` and `target` (the file, setting or role to change, checked against the evidence the agent retrieved)
- `proposed_change`, always starting with "PROPOSED (NOT APPLIED)", plus a CONTAINMENT line when a guard would stop one bad input from blocking the pipeline
- `risks`, `impacted_components` (taken from the diagnosis and the dependency map), `validation_approach` and `rollback`
- `applied_status`, which is always "NOT APPLIED"

The package status stays `pending_human_decision`. `report.html` shows the recommendation with a NOT APPLIED badge and display-only Approve / Reject / Request more investigation buttons. They store nothing, and a human decides outside the tool.

Run one incident:

    python -m src.agent --incident sample_incidents/inc_001_extract_schedule_shift --out output/inc_001

Outputs for 11 incidents (the five inc_001-005, inc_006 and five case_* bundles) are in `submission_outputs/`.

Known limits: the proposed change is not executed or tested; the free Gemini tier returns frequent 503 delays; confidence is capped at 0.8; an incident headline can follow a red herring (inc_003); token totals count only calls made in that run, not answers reused from the local cache.
