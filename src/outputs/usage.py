"""Usage tracker + usage declaration (Person C).

The agent (Person A) calls:
    usage = UsageTracker(seed=42).start()
    usage.record_model_call("model-name", "version", input_tokens, output_tokens)   # per LLM call
    usage.record_tool_call("read_log")                                              # per tool call
    usage.add_external_service("Anthropic API")                                     # if any
    package.usage = usage.stop_and_declare()

render() then writes usage_declaration.json / .md next to the package.
"""
from __future__ import annotations

import time
from collections import Counter
from typing import Optional, Union

from src.schemas.models import UsageDeclaration


class UsageTracker:
    def __init__(self, seed: Optional[int] = None) -> None:
        self.seed = seed
        self._models: dict = {}
        self._tools: Counter = Counter()
        self._external: list = []
        self._t0: Optional[float] = None
        self._elapsed = 0.0

    # timing ---------------------------------------------------------------
    def start(self) -> "UsageTracker":
        self._t0 = time.monotonic()
        return self

    def stop(self) -> float:
        if self._t0 is not None:
            self._elapsed += time.monotonic() - self._t0
            self._t0 = None
        return self._elapsed

    def __enter__(self) -> "UsageTracker":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()

    # counting -------------------------------------------------------------
    def record_model_call(self, model: str, version: str = "unspecified",
                          input_tokens: int = 0, output_tokens: int = 0) -> None:
        rec = self._models.setdefault((model, version), {"calls": 0, "in": 0, "out": 0})
        rec["calls"] += 1
        rec["in"] += int(input_tokens or 0)
        rec["out"] += int(output_tokens or 0)

    def record_tool_call(self, tool: str = "unknown", count: int = 1) -> None:
        self._tools[tool] += int(count)

    def add_external_service(self, name: str) -> None:
        if name and name not in self._external:
            self._external.append(name)

    # result ---------------------------------------------------------------
    def declaration(self) -> UsageDeclaration:
        elapsed = self._elapsed + ((time.monotonic() - self._t0) if self._t0 is not None else 0.0)
        models = [
            {"name": m, "version": v, "calls": str(r["calls"]),
             "input_tokens": str(r["in"]), "output_tokens": str(r["out"])}
            for (m, v), r in self._models.items()
        ]
        return UsageDeclaration(
            models=models,
            input_tokens=sum(r["in"] for r in self._models.values()),
            output_tokens=sum(r["out"] for r in self._models.values()),
            tool_calls=sum(self._tools.values()),
            wall_clock_seconds=round(elapsed, 2),
            external_services=list(self._external),
            seed=self.seed,
        )

    def stop_and_declare(self) -> UsageDeclaration:
        self.stop()
        return self.declaration()


def declaration_markdown(decl: Union[UsageDeclaration, dict]) -> str:
    d = decl if isinstance(decl, UsageDeclaration) else UsageDeclaration(**decl)
    lines = ["# Usage declaration", "",
             "| Model | Version | Calls | Input tokens | Output tokens |",
             "|---|---|---|---|---|"]
    if d.models:
        for m in d.models:
            lines.append("| %s | %s | %s | %s | %s |" % (
                m.get("name", ""), m.get("version", ""), m.get("calls", ""),
                m.get("input_tokens", ""), m.get("output_tokens", "")))
    else:
        lines.append("| (no model calls) | | 0 | 0 | 0 |")
    lines += [
        "",
        "- Total input tokens: %d" % d.input_tokens,
        "- Total output tokens: %d" % d.output_tokens,
        "- Tool calls: %d (all read-only)" % d.tool_calls,
        "- Wall-clock time: %.2f s" % d.wall_clock_seconds,
        "- External services: %s" % (", ".join(d.external_services) if d.external_services else "none declared"),
        "- Seed: %s" % (d.seed if d.seed is not None else "not set"),
        "",
    ]
    return "\n".join(lines)
