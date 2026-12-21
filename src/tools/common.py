"""Shared helpers: ToolResult building (+ sanitize), compact formatting, time ranges."""
from __future__ import annotations

import itertools
import re
from datetime import datetime, timezone
from typing import Any

from ..schemas.models import ToolResult
from . import _stubs
from .base import ToolOutput
from .normalize import Record, find_field, parse_ts, severity_rank

MAX_CONTENT_CHARS = 8000
_ids = itertools.count(1)


def reset_ids() -> None:
    """Tests only: restart tool_call_id numbering."""
    global _ids
    _ids = itertools.count(1)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def clip(text: str, limit: int = MAX_CONTENT_CHARS) -> str:
    if len(text) <= limit:
        return text
    keep = limit - 40
    return text[:keep].rstrip() + f"\n... [truncated {len(text) - keep} chars]"


def make_result(tool: str, args: dict[str, Any], out: ToolOutput) -> ToolResult:
    """The ONLY place a ToolResult is built: clip -> sanitize -> wrap."""
    text, flags = _stubs.sanitizer()[1](clip(out.content))
    return ToolResult(
        tool_call_id=f"tc-{next(_ids):04d}", tool=tool, args=dict(args), content=text,
        source_ref=out.source_ref or "n/a", timestamp=now_iso(), injection_flags=flags)


# ---------------------------------------------------------------- formatting
def clip_message(msg: str, max_chars: int = 300, max_lines: int = 4) -> str:
    lines = [ln.rstrip() for ln in msg.split("\n") if ln.strip()] or [""]
    if len(lines) > max_lines:
        lines = [lines[0], f"... ({len(lines) - 3} more lines)"] + lines[-2:]
    lines = [ln if len(ln) <= max_chars else ln[: max_chars - 1] + "\u2026" for ln in lines]
    return "\n    ".join(lines)


def record_id(r: Record) -> str:
    if isinstance(r.raw, dict):
        v = find_field(r.raw, ("alert_id", "id", "incident_id"), max_depth=0)
        return str(v) if v is not None else ""
    return ""


def fmt_record(r: Record, max_msg: int = 300) -> str:
    rid = record_id(r)
    head = " ".join(p for p in (r.timestamp or "no-ts", r.severity,
                                f"{r.component}" if r.component else "",
                                f"(id={rid})" if rid else "") if p)
    return f"[{r.source_ref}] {head}: {clip_message(r.message, max_msg)}"


def refs_summary(refs: list[str], show: int = 3) -> str:
    refs = [r for r in refs if r]
    if not refs:
        return ""
    s = "; ".join(refs[:show])
    return s + (f" (+{len(refs) - show} more)" if len(refs) > show else "")


def clamp(value: Any, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def check_min_severity(sev: str | None) -> int | None:
    if not sev:
        return None
    rank = severity_rank(sev)
    if rank < 0:
        raise ValueError(f"unknown severity '{sev}' (use DEBUG, INFO, WARNING, ERROR, CRITICAL)")
    return rank


# ---------------------------------------------------------------- time ranges
def _one(x: Any) -> datetime | None:
    if x is None or (isinstance(x, str) and not x.strip()):
        return None
    dt = parse_ts(x)
    if dt is None:
        raise ValueError(f"cannot parse time '{x}' (use ISO-8601, e.g. 2024-05-01T10:00:00Z)")
    return dt


parse_one = _one


def numbered(lines: list[str], start: int = 1, max_chars: int = 400) -> list[str]:
    """Line-numbered display: "  12| text"."""
    return [f"{i:>4}| {ln if len(ln) <= max_chars else ln[:max_chars - 1] + chr(8230)}"
            for i, ln in enumerate(lines, start)]


def parse_time_range(tr: Any) -> tuple[datetime | None, datetime | None]:
    """Accepts 'start/end', 'start..end', 'start to end', {'start','end'}, [start, end], or a lone
    start. Either side may be empty."""
    if tr in (None, "", {}, []):
        return None, None
    if isinstance(tr, dict):
        s = tr.get("start") or tr.get("from") or tr.get("since")
        e = tr.get("end") or tr.get("to") or tr.get("until")
    elif isinstance(tr, (list, tuple)):
        if len(tr) != 2:
            raise ValueError("time_range list must have exactly 2 items [start, end]")
        s, e = tr
    else:
        parts = re.split(r"\s*(?:/|\.\.|\s+to\s+)\s*", str(tr).strip(), maxsplit=1)
        s, e = parts[0], (parts[1] if len(parts) > 1 else None)
    start, end = _one(s), _one(e)
    if start and end and start > end:
        start, end = end, start
    return start, end


def in_range(r: Record, start: datetime | None, end: datetime | None) -> bool:
    if r.ts is None:
        return False
    return not ((start and r.ts < start) or (end and r.ts > end))


def echo_filters(**kw: Any) -> str:
    return " ".join(f"{k}={v!r}" for k, v in kw.items() if v not in (None, "", {}, []))
