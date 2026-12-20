\# Shared Contract (do not change without telling the team)



Layout:

\- src/agent/ (A), src/tools/ (B), src/safety/ (C), src/outputs/ (C)

\- src/schemas/models.py (C), playbooks/ (A), sample\_incidents/, docs/, tests/



ToolResult (pydantic):

&#x20; tool\_call\_id: str, tool: str, args: dict,

&#x20; content: str (already sanitized), source\_ref: str,

&#x20; timestamp: str, injection\_flags: list\[str]



Tools entry point (B): src/tools/registry.py

&#x20; call\_tool(name: str, \*\*args) -> ToolResult

&#x20; list\_tools() -> list of {name, description, args\_schema}

&#x20; load\_bundle(path: str) -> None   # points all tools at one incident bundle



Safety (C):

&#x20; safety.sanitize(text: str) -> SanitizedText(text, masked\_count, injection\_flags)



Ledger (C):

&#x20; ledger.add(tool\_result, excerpt) -> evidence\_id

&#x20; ledger.validate(root\_cause) -> list of problems (empty = ok)



Trace (C):

&#x20; trace.log(event: dict) appends to a per-incident JSONL file



Outputs (C):

&#x20; outputs.render(package: ApprovalPackage, out\_dir) writes

&#x20; package.json, report.html, trace.jsonl



Rules:

\- Agent is read-only. No write/delete/restart functions anywhere.

\- ApprovalPackage status is always "pending\_human\_decision".

\- No hard-coding to incidents, error strings or table names.

\- Never commit secrets. Use .env (ignored by git).

