"""Single place where the agent imports B's tools and C's safety modules.
Uses the real ones when merged, otherwise falls back to stubs."""
from . import stubs

try:
    from src.tools import registry as _registry
    call_tool, list_tools = _registry.call_tool, _registry.list_tools
    TOOLS_REAL = True
except Exception:
    _registry = None
    call_tool, list_tools = stubs.call_tool, stubs.list_tools
    TOOLS_REAL = False

try:
    from src.safety import ledger as _ledger
except Exception:
    _ledger = None
try:
    from src.safety import trace as _trace
except Exception:
    _trace = None


def load_bundle(path: str) -> None:
    if _registry is not None and hasattr(_registry, "load_bundle"):
        _registry.load_bundle(path)


def ledger_add(tool_result, excerpt: str) -> str:
    if _ledger is not None and hasattr(_ledger, "add"):
        return _ledger.add(tool_result, excerpt)
    return stubs.ledger.add(tool_result, excerpt)


def ledger_validate(root_cause) -> list:
    if _ledger is not None and hasattr(_ledger, "validate"):
        return _ledger.validate(root_cause)
    return stubs.ledger.validate(root_cause)


def trace_log(event: dict) -> None:
    if _trace is not None and hasattr(_trace, "log"):
        _trace.log(event)