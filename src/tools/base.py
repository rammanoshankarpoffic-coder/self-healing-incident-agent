"""Tool plumbing: ToolOutput, ToolSpec and the @tool decorator (no bundle or safety logic here)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Sequence


@dataclass
class ToolOutput:
    content: str            # compact text; sanitized later by common.make_result
    source_ref: str = ""    # where the evidence came from (file:line range, timestamp...)


@dataclass
class ToolSpec:
    name: str
    description: str
    properties: dict[str, dict]
    required: list[str]
    fn: Callable[..., ToolOutput]

    def schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": self.properties, "required": self.required}


TOOLS: dict[str, ToolSpec] = {}


def tool(name: str, description: str, properties: dict[str, dict], required: Sequence[str] = ()):
    """Register a read-only tool. fn(bundle, **args) -> ToolOutput."""
    def deco(fn: Callable[..., ToolOutput]):
        TOOLS[name] = ToolSpec(name, description, properties, list(required), fn)
        return fn
    return deco
