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


def to_root_cause(rc: dict):
    """Build C's real RootCause model from the agent's dict."""
    from src.schemas.models import RootCause, Claim
    claims = [
        Claim(statement=str(s.get("step", "")),
              evidence_ids=[str(e) for e in (s.get("evidence_ids") or [])],
              quote=str(s.get("quote", "")))
        for s in (rc.get("causal_chain") or [])
    ]
    ids = sorted({i for c in claims for i in c.evidence_ids})
    return RootCause(
        symptom=str(rc.get("symptom", "")),
        cause=str(rc.get("underlying_cause", "")),
        where=str(rc.get("where", "")),
        causal_chain=[c.statement for c in claims],
        claims=claims,
        confidence=float(rc.get("confidence", 0) or 0),
        evidence_ids=ids,
        missing_evidence=[str(m) for m in (rc.get("missing_evidence") or [])],
    )


def ledger_validate(root_cause) -> list:
    if _ledger is None or not hasattr(_ledger, "validate"):
        return stubs.ledger.validate(root_cause)
    try:
        obj = to_root_cause(root_cause) if isinstance(root_cause, dict) else root_cause
        return [str(p) for p in _ledger.validate(obj)]
    except Exception as e:
        return [f"could not validate root cause: {type(e).__name__}: {str(e)[:200]}"]


def trace_log(event: dict) -> None:
    if _trace is not None and hasattr(_trace, "log"):
        _trace.log(event)


def start_incident(incident_id: str, out_dir: str) -> None:
    if _ledger is not None and hasattr(_ledger, "reset"):
        _ledger.reset()
    if _trace is not None and hasattr(_trace, "start"):
        from pathlib import Path
        _trace.start(incident_id, out_dir=out_dir)
        # C's start() nests the file under <out_dir>/<incident_id>/.
        # Point the tracer straight at <out_dir>/trace.jsonl instead,
        # which is where the renderer looks.
        if hasattr(_trace, "Tracer"):
            _trace._current = _trace.Tracer(incident_id, Path(out_dir) / "trace.jsonl")