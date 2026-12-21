"""Turn heterogeneous records into one normalized shape.

Nothing here knows about a specific incident, table or error string. It only
knows common *field-name aliases* (ts/time/@timestamp ...) and common formats.
To support a new naming convention, add the alias to the tuples below.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

# ---- field aliases (priority order, case-insensitive, searched 3 levels deep) ----
TS_KEYS = ("timestamp", "ts", "time", "@timestamp", "event_time", "eventtime", "datetime",
           "start_time", "started_at", "starttime", "startsat", "occurred_at", "created_at", "createtime",
           "date", "updated_at", "updatetime")
COMPONENT_KEYS = ("component", "service", "service_name", "pipeline", "pipeline_name", "dag_id",
                  "job", "job_name", "resource", "system", "table", "logger", "app", "module",
                  "source")
SEVERITY_KEYS = ("severity", "level", "lvl", "log_level", "loglevel")
MESSAGE_KEYS = ("message", "msg", "text", "textpayload", "description", "summary",
                "error_message", "error", "detail", "details", "body", "reason", "event")

_SEVERITY_MAP = {
    "DEBUG": "DEBUG", "TRACE": "DEBUG", "INFO": "INFO", "INFORMATION": "INFO", "NOTICE": "INFO",
    "WARN": "WARNING", "WARNING": "WARNING", "ERR": "ERROR", "ERROR": "ERROR",
    "CRIT": "CRITICAL", "CRITICAL": "CRITICAL", "FATAL": "CRITICAL", "SEVERE": "CRITICAL",
    "EMERGENCY": "CRITICAL", "P1": "CRITICAL", "P2": "ERROR", "P3": "WARNING", "P4": "INFO",
}
SEVERITY_RANK = {"DEBUG": 0, "INFO": 1, "WARNING": 2, "ERROR": 3, "CRITICAL": 4}


def normalize_severity(value: Any) -> str:
    if value is None:
        return ""
    s = str(value).strip().upper()
    return _SEVERITY_MAP.get(s, s)


def severity_rank(sev: str) -> int:
    return SEVERITY_RANK.get(normalize_severity(sev), -1)


# ------------------------------------------------------------------ timestamps
_ISO_RE = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?(?:[.,](\d+))?)?"
    r"\s*(Z|UTC|[+-]\d{2}(?::?\d{2})?)?$"
)
_FALLBACK_FORMATS = ("%d/%b/%Y:%H:%M:%S %z", "%Y/%m/%d %H:%M:%S", "%Y%m%dT%H%M%SZ",
                     "%d/%m/%Y %H:%M:%S", "%b %d %Y %H:%M:%S")


def _from_epoch(x: float) -> datetime | None:
    if x > 1e11:  # milliseconds
        x /= 1000.0
    try:
        return datetime.fromtimestamp(x, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def parse_ts(value: Any) -> datetime | None:
    """Parse many timestamp shapes into an aware UTC datetime (naive = UTC)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        return _from_epoch(float(value))
    s = str(value).strip().strip("[]").strip()
    if not s:
        return None
    if re.fullmatch(r"\d{9,13}(\.\d+)?", s):
        return _from_epoch(float(s))
    m = _ISO_RE.match(s)
    if m:
        y, mo, d, hh, mi, ss, frac, tz = m.groups()
        try:
            micro = int((frac or "0")[:6].ljust(6, "0"))
            dt = datetime(int(y), int(mo), int(d), int(hh or 0), int(mi or 0), int(ss or 0), micro)
        except ValueError:
            return None
        offset = timedelta(0)
        if tz and tz not in ("Z", "UTC"):
            sign = -1 if tz[0] == "-" else 1
            digits = tz[1:].replace(":", "")
            offset = sign * timedelta(hours=int(digits[:2]), minutes=int(digits[2:4] or 0))
        return (dt - offset).replace(tzinfo=timezone.utc)
    for fmt in _FALLBACK_FORMATS:
        try:
            dt = datetime.strptime(s, fmt)
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def to_iso(dt: datetime | None) -> str:
    if dt is None:
        return ""
    dt = dt.astimezone(timezone.utc)
    spec = "seconds" if dt.microsecond == 0 else "milliseconds"
    return dt.isoformat(timespec=spec).replace("+00:00", "Z")


# ------------------------------------------------------------------ field lookup
def _scalar(v: Any) -> bool:
    return isinstance(v, (str, int, float)) and not isinstance(v, bool) and str(v).strip() != ""


def find_field(raw: dict, keys: tuple[str, ...], max_depth: int = 2) -> Any:
    """First scalar value for any alias; top-level beats nested; alias order = priority."""
    wanted = [k.lower() for k in keys]
    level = [raw]
    for _ in range(max_depth + 1):
        for key in wanted:
            for d in level:
                for dk, dv in d.items():
                    if str(dk).lower() == key and _scalar(dv):
                        return dv
        level = [v for d in level for v in d.values() if isinstance(v, dict)]
        if not level:
            break
    return None


# ------------------------------------------------------------------ records
@dataclass
class Record:
    timestamp: str      # ISO-8601 UTC ("" if unknown)
    ts: datetime | None
    component: str
    severity: str
    message: str
    source_ref: str     # "logs/etl.log:12-15" or "alerts/a.json#3"
    category: str
    raw: Any
    _text: str | None = None

    def search_text(self) -> str:
        if self._text is None:
            try:
                raw = json.dumps(self.raw, default=str, ensure_ascii=False)
            except (TypeError, ValueError):
                raw = str(self.raw)
            self._text = f"{self.message}\n{raw}".lower()
        return self._text

    def to_dict(self, include_raw: bool = False) -> dict:
        d = {"timestamp": self.timestamp, "component": self.component, "severity": self.severity,
             "message": self.message, "source_ref": self.source_ref, "category": self.category}
        if include_raw:
            d["raw"] = self.raw
        return d


def _fallback_message(raw: dict) -> str:
    parts = [f"{k}={v}" for k, v in raw.items() if _scalar(v)][:12]
    if parts:
        return " ".join(parts)[:500]
    return json.dumps(raw, default=str, ensure_ascii=False)[:500]


def normalize_record(payload: Any, source_ref: str, category: str,
                     default_component: str = "") -> Record:
    if isinstance(payload, dict):
        raw: Any = payload
        ts = parse_ts(find_field(payload, TS_KEYS))
        comp = find_field(payload, COMPONENT_KEYS)
        sev = find_field(payload, SEVERITY_KEYS)
        msg = find_field(payload, MESSAGE_KEYS)
        message = str(msg) if msg is not None else _fallback_message(payload)
    else:
        raw = payload
        ts, comp, sev, message = None, None, None, str(payload)
    return Record(
        timestamp=to_iso(ts), ts=ts,
        component=str(comp) if comp is not None else default_component,
        severity=normalize_severity(sev), message=message,
        source_ref=source_ref, category=category, raw=raw,
    )


# ------------------------------------------------------------------ dependency graph
UP_KEYS = ("upstream", "upstreams", "depends_on", "dependson", "dependencies", "inputs", "sources",
           "reads_from", "parents", "requires")
DOWN_KEYS = ("downstream", "downstreams", "feeds", "consumers", "outputs", "sinks", "writes_to",
             "children", "used_by", "dependents")
_WRAPPER_KEYS = ("components", "nodes", "services", "graph", "pipelines", "systems", "tables")
_EDGE_LIST_KEYS = ("edges", "links", "relations", "relationships", "lineage", "dependencies")
_FROM_KEYS = ("from", "source", "src", "upstream", "parent", "producer")
_TO_KEYS = ("to", "target", "dst", "dest", "downstream", "child", "consumer")
_NAME_KEYS = ("name", "id", "component", "service", "label")
_ARROW_RE = re.compile(r"\s*(?:-+>|=+>|\u2192)\s*")
_LABEL_RE = re.compile(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}")


def _lower_map(d: dict) -> dict:
    return {str(k).lower(): k for k in d}


def _names(v: Any) -> list[str]:
    if _scalar(v):
        return [str(v).strip()]
    out: list[str] = []
    if isinstance(v, list):
        for x in v:
            if _scalar(x):
                out.append(str(x).strip())
            elif isinstance(x, dict):
                n = find_field(x, _NAME_KEYS, max_depth=0)
                if n is not None:
                    out.append(str(n).strip())
    return out


def _node(name: str, val: Any, out: set) -> None:
    if isinstance(val, list):               # "comp: [a, b]" == depends_on a, b
        for u in _names(val):
            out.add((u, name))
    elif isinstance(val, dict):
        lm = _lower_map(val)
        for k in UP_KEYS:
            if k in lm:
                for u in _names(val[lm[k]]):
                    out.add((u, name))
        for k in DOWN_KEYS:
            if k in lm:
                for d in _names(val[lm[k]]):
                    out.add((name, d))


def _from_list(items: list, out: set) -> None:
    for it in items:
        if isinstance(it, str):
            out.update(edges_from_text(it))
        elif isinstance(it, (list, tuple)) and len(it) == 2:
            out.add((str(it[0]).strip(), str(it[1]).strip()))
        elif isinstance(it, dict):
            lm = _lower_map(it)
            a = next((it[lm[k]] for k in _FROM_KEYS if k in lm and _scalar(it[lm[k]])), None)
            b = next((it[lm[k]] for k in _TO_KEYS if k in lm and _scalar(it[lm[k]])), None)
            if a is not None and b is not None:
                out.add((str(a).strip(), str(b).strip()))
            else:
                name = find_field(it, _NAME_KEYS, max_depth=0)
                if name is not None:
                    _node(str(name).strip(), it, out)


def _collect(data: Any, out: set, depth: int = 0) -> None:
    if depth > 3:
        return
    if isinstance(data, list):
        _from_list(data, out)
        return
    if not isinstance(data, dict):
        return
    lm = _lower_map(data)
    found = False
    for k in _EDGE_LIST_KEYS:
        if k in lm and isinstance(data[lm[k]], list):
            _from_list(data[lm[k]], out)
            found = True
    for k in _WRAPPER_KEYS:
        if k in lm:
            _collect(data[lm[k]], out, depth + 1)
            found = True
    if not found:
        for name, val in data.items():
            _node(str(name), val, out)


def edges_from_dependency_data(data: Any) -> list[tuple[str, str]]:
    """Return sorted (upstream, downstream) pairs; data flows upstream -> downstream."""
    out: set[tuple[str, str]] = set()
    _collect(data, out)
    return sorted((a, b) for a, b in out if a and b and a != b)


def edges_from_text(text: str) -> list[tuple[str, str]]:
    """Parse 'a -> b -> c' lines (plain text, mermaid, dot)."""
    out: set[tuple[str, str]] = set()
    for line in text.splitlines():
        line = _LABEL_RE.sub("", line)
        parts = [p.strip(" \t\"';") for p in _ARROW_RE.split(line)]
        parts = [p for p in parts if p]
        if len(parts) >= 2 and _ARROW_RE.search(line):
            for a, b in zip(parts, parts[1:]):
                out.add((a, b))
    return sorted(out)
