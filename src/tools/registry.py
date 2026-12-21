"""Tools entry point (contract with Person A):

    load_bundle(path)            -> Bundle  (selects the incident bundle all tools read from)
    call_tool(name, **args)      -> ToolResult   (never raises; failures come back as 'ERROR: ...')
    list_tools()                 -> [{name, description, args_schema}]

Read-only by construction: only read tools are registered, and every file access goes
through guard.PathGuard.
"""
from __future__ import annotations

from typing import Any

from ..schemas.models import ToolResult
from .base import TOOLS, ToolOutput
from .bundle import Bundle
from .common import make_result
from .guard import GuardViolation, PathLike
from . import alerts, changes, deps, files, gitops, incidents, logs, runs, timeline  # noqa: F401  (registers tools)

_state: dict[str, Bundle | None] = {"bundle": None}


def load_bundle(path: PathLike) -> Bundle:
    _state["bundle"] = Bundle(path)
    return _state["bundle"]  # type: ignore[return-value]


def current_bundle() -> Bundle | None:
    return _state["bundle"]


def list_tools() -> list[dict[str, Any]]:
    return [{"name": s.name, "description": s.description, "args_schema": s.schema()}
            for s in sorted(TOOLS.values(), key=lambda s: s.name)]


def _error(name: str, args: dict, msg: str) -> ToolResult:
    return make_result(name, args, ToolOutput(f"ERROR: {msg}", "n/a"))


def call_tool(name: str, **args: Any) -> ToolResult:
    args = {k: v for k, v in args.items() if v is not None}     # LLMs often send null
    spec = TOOLS.get(name)
    if spec is None:
        return _error(name, args, f"unknown tool '{name}'. Available: {', '.join(sorted(TOOLS))}")
    unknown = sorted(set(args) - set(spec.properties))
    missing = [r for r in spec.required if r not in args]
    if unknown or missing:
        return _error(name, args, f"bad arguments (unknown: {unknown or 'none'}, missing: {missing or 'none'}). "
                                  f"Schema: {spec.schema()}")
    bundle = _state["bundle"]
    if bundle is None:
        return _error(name, args, "no incident bundle loaded (call load_bundle(path) first)")
    try:
        return make_result(name, args, spec.fn(bundle, **args))
    except GuardViolation as exc:
        return _error(name, args, f"BLOCKED by read-only guard: {exc}")
    except (ValueError, FileNotFoundError) as exc:
        return _error(name, args, str(exc))
    except Exception as exc:  # a tool bug must not crash the agent loop
        return _error(name, args, f"{type(exc).__name__}: {exc}")
