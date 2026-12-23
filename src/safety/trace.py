"""Per-incident reasoning trace (Person C).

Contract:  trace.log(event: dict)  appends one JSON line to the incident's JSONL file.

    from src.safety import trace
    trace.start("INC-1042", out_dir="output")      # once per incident
    trace.log({"type": "tool_call", "tool": "read_log", "args": {...}})

Every string in every event is run through the sanitizer first, so secrets / personal data
never reach the trace file. Suggested event types: incident_received, tool_call, tool_result,
evidence_added, hypothesis_opened, hypothesis_closed, loop_back, diagnosis, recommendation,
validation, package_ready.
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel

from src.safety.sanitize import sanitize as _sanitize


# A dict key like "password" / "api_key" means its VALUE is secret, even if the value alone
# looks harmless. (Key must END with the word, so "max_tokens" is not touched.)
_SECRET_KEY = re.compile(r"(?i)(password|passwd|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|private[_-]?key|credentials?)$")


def _mask(obj: Any) -> Any:
    if isinstance(obj, str):
        return _sanitize(obj).text
    if isinstance(obj, BaseModel):
        return _mask(obj.model_dump())
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            key = str(_mask(str(k)))
            if _SECRET_KEY.search(str(k)) and v is not None and v != "":
                out[key] = "[REDACTED:SECRET]"
            else:
                out[key] = _mask(v)
        return out
    if isinstance(obj, (list, tuple, set)):
        return [_mask(v) for v in obj]
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    return _mask(str(obj))


def _safe_name(incident_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", incident_id) or "incident"


class Tracer:
    def __init__(self, incident_id: str, path: "str | os.PathLike[str]") -> None:
        self.incident_id = incident_id
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._seq = 0
        if self.path.exists():                       # continue numbering if file already exists
            with open(self.path, encoding="utf-8") as f:
                self._seq = sum(1 for line in f if line.strip())

    def log(self, event: dict) -> dict:
        masked = _mask(dict(event))
        with self._lock:
            self._seq += 1
            record = dict(masked)
            record.setdefault("type", "event")
            record["seq"] = self._seq
            record["ts"] = datetime.now(timezone.utc).isoformat()
            record["incident_id"] = self.incident_id
            with open(self.path, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
                f.flush()
        return record


def read_trace(path: "str | os.PathLike[str]") -> list[dict]:
    """Load a trace file (bad lines are skipped, never raise)."""
    events: list[dict] = []
    p = Path(path)
    if not p.exists():
        return events
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return events


# ---------------------------------------------------------------- module-level API (contract)
_current: Optional[Tracer] = None


def _guard_hook(event: dict) -> None:
    """Receives Person B's guard violations (guard.set_trace_hook) and writes them to the trace."""
    try:
        if _current is not None:
            _current.log({**dict(event), "type": str(event.get("event", "guard_violation"))})
    except Exception:
        pass   # logging a violation must never break a tool


def start(incident_id: str, out_dir: "str | os.PathLike[str] | None" = None) -> Tracer:
    """Begin tracing an incident. File: <out_dir>/<incident_id>/trace.jsonl"""
    global _current
    base = Path(out_dir or os.environ.get("OUTPUT_DIR", "output"))
    _current = Tracer(incident_id, base / _safe_name(incident_id) / "trace.jsonl")
    try:
        from src.tools import guard
        guard.set_trace_hook(_guard_hook)   # blocked write attempts now reach trace.jsonl
    except Exception:
        pass   # tools not installed or hook API changed: the trace itself still works
    return _current


def current() -> Optional[Tracer]:
    return _current


def log(event: dict) -> dict:
    if _current is None:
        raise RuntimeError("trace.start(incident_id) must be called before trace.log(...)")
    return _current.log(event)
