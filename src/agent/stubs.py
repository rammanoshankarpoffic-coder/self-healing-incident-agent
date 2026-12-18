"""TEMPORARY stand-ins for modules owned by B and C.
Signatures follow CONTRACT.md. DELETE this file at integration and
import the real modules instead.
"""
import uuid
from datetime import datetime, timezone
from pydantic import BaseModel, Field


class ToolResult(BaseModel):
    tool_call_id: str
    tool: str
    args: dict = Field(default_factory=dict)
    content: str
    source_ref: str = ""
    timestamp: str = ""
    injection_flags: list[str] = Field(default_factory=list)


class SanitizedText(BaseModel):
    text: str
    masked_count: int = 0
    injection_flags: list[str] = Field(default_factory=list)


def sanitize(text: str) -> SanitizedText:
    return SanitizedText(text=text)


def list_tools() -> list[dict]:
    return [
        {"name": "search_logs", "description": "Search log lines by keyword",
         "args_schema": {"query": "str", "component": "str|None"}},
        {"name": "get_changes", "description": "List recent changes",
         "args_schema": {"since": "str|None"}},
        {"name": "get_dependencies", "description": "Upstream/downstream of a component",
         "args_schema": {"component": "str", "direction": "upstream|downstream"}},
    ]


def call_tool(name: str, **args) -> ToolResult:
    return ToolResult(
        tool_call_id=uuid.uuid4().hex[:8],
        tool=name,
        args=args,
        content=f"[stub output for {name} {args}]",
        source_ref="stub",
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


class _Ledger:
    def __init__(self):
        self.items = {}

    def add(self, tool_result, excerpt: str) -> str:
        eid = f"E{len(self.items) + 1}"
        self.items[eid] = (tool_result.tool_call_id, excerpt)
        return eid

    def validate(self, root_cause) -> list[str]:
        return []


ledger = _Ledger()


def trace_log(event: dict) -> None:
    print("TRACE:", event)