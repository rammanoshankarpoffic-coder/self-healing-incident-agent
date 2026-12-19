# Design document outline (max 4 pages)

Owner of the final text: Person C. Section owners supply the content marked TODO.
Page budget in brackets.

## 1. Architecture [0.75 page]
- Diagram: signal -> observe/detect -> investigate -> diagnose -> recommend -> approval package -> HUMAN GATE.
- Components and owners: agent core (A), tools (B), safety / outputs / schemas (C).
- Data contract: `src/schemas/models.py`, tool registry, ledger, trace.
- TODO (A): loop-back rules and how loops are recorded in the trace.

## 2. Investigation framework and templates [0.9 page]
- Playbook per failure class (nine classes) and what each playbook contains.
- Generic fallback strategy for unseen classes.
- Hypothesis lifecycle: open, gather evidence, confirm or reject.
- TODO (A): playbook format and an example.

## 3. How to add a new failure class [0.35 page]
- Steps: add a playbook file, add a value to `FailureDomain` if needed, add a sample incident, add a test.
- No agent code rewrite required.
- TODO (A): confirm the exact steps.

## 4. Tools [0.4 page]
- Read-only tool list, argument schemas, how writes are refused and logged.
- Every tool result is sanitized before the agent sees it.
- TODO (B): tool table.

## 5. Guardrails [1.0 page]   (drafted by Person C)
| Rule from the problem statement | How it is enforced |
|---|---|
| Read-only investigation | Tools expose read operations only (B). The package model cannot represent "applied". |
| Human approval gate | `ApprovalPackage.status` is a literal `pending_human_decision`; assignment of any other value raises; the renderer re-checks before writing. |
| Evidence grounding | `ledger.add` stores exact excerpts only if they exist in the tool output; `ledger.validate` rejects unknown evidence ids and quotes that are not in the retrieved output. |
| Untrusted data handling | `sanitize` flags injection patterns (instruction override, role-play, fake system markers, command requests, approval bypass, exfiltration requests); text is wrapped in untrusted-data delimiters; the report shows a warning. |
| Sensitive data protection | Regex masking of keys, tokens, passwords, connection-string passwords, emails, phone numbers, card / Aadhaar / PAN numbers and labelled names, applied to tool output, trace, package and report. Nothing is sent outside the approved environment (TODO A: state the LLM provider). |
| Honest uncertainty | No evidence: confidence at most 0.2. One source only: at most 0.6. Gaps listed: at most 0.8. Below 0.5: missing evidence must be listed. |
| Time and cost budget | `UsageTracker` counts model calls, tokens, tool calls and wall-clock time. TODO (A): budget limit. |
| Reproducibility | Seed and model versions in the usage declaration; full trace per incident. TODO (A): prompts and settings. |

## 6. Known limits [0.6 page]
- Masking is pattern-based: a name written in plain prose is not detected.
- Injection detection is pattern-based: a novel phrasing may be missed (it is still wrapped as data).
- Confidence thresholds are heuristics, not calibrated probabilities.
- TODO (A, B): agent and tool limits; classes the playbooks cover least.

## Appendix (not counted)
- Usage declaration, licence list (`docs/THIRD_PARTY_LICENSES.md`), sample approval package.
