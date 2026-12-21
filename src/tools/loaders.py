"""File-format loaders. Easy to extend:

    from src.tools.loaders import register_loader

    @register_loader(".xml")
    def load_xml(path):
        yield "#1", {"message": "..."}      # (location suffix, payload)

A loader yields ``(loc, payload)`` pairs:
* ``loc``  - suffix appended to the file path for source_ref: ":12", ":12-15", "#3" or ""
* ``payload`` - dict (preferred) or str
Loaders only READ. They receive paths already approved by PathGuard.
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any, Callable, Iterator

Loader = Callable[[Path], Iterator[tuple[str, Any]]]
_LOADERS: dict[str, Loader] = {}
_DOC_LOADERS: dict[str, Loader] = {}
DOC_CATEGORIES = frozenset({"past_incidents"})   # md/txt/rst are whole documents here

# JSON/YAML wrapper keys: {"alerts": [ {...}, {...} ]} -> iterate the inner list.
WRAPPER_KEYS = ("alerts", "events", "records", "items", "entries", "data", "results", "runs",
                "logs", "commits", "incidents", "changes", "changelog", "deployments", "metrics",
                "rows", "history", "hits")


class LoaderError(RuntimeError):
    pass


def register_loader(*exts: str, doc: bool = False):
    def deco(fn: Loader) -> Loader:
        for e in exts:
            (_DOC_LOADERS if doc else _LOADERS)[e.lower()] = fn
        return fn
    return deco


def get_loader(path: Path, category: str | None = None) -> Loader | None:
    ext = path.suffix.lower()
    if category in DOC_CATEGORIES and ext in _DOC_LOADERS:
        return _DOC_LOADERS[ext]
    if ext in _LOADERS:
        return _LOADERS[ext]
    if category == "logs":
        return load_text_log
    return None


def supported_extensions() -> list[str]:
    return sorted(set(_LOADERS) | set(_DOC_LOADERS))


def _lines(path: Path) -> Iterator[str]:
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        yield from f


def _text(path: Path) -> str:
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def _iter_data(data: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = None
        lm = {str(k).lower(): k for k in data}
        for w in WRAPPER_KEYS:
            if w in lm and isinstance(data[lm[w]], list):
                items = data[lm[w]]
                break
        if items is None:
            items = [data]
    else:
        items = [data]
    for i, item in enumerate(items, 1):
        yield f"#{i}", item


# ---------------------------------------------------------------- json / jsonl
@register_loader(".json")
def load_json(path: Path):
    text = _text(path)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        yield from load_jsonl(path)          # .json file that is really JSON-lines
        return
    yield from _iter_data(data)


@register_loader(".jsonl", ".ndjson")
def load_jsonl(path: Path):
    for n, line in enumerate(_lines(path), 1):
        line = line.strip()
        if not line:
            continue
        try:
            yield f":{n}", json.loads(line)
        except json.JSONDecodeError:
            yield f":{n}", line              # keep it, as plain text


# ---------------------------------------------------------------- csv
@register_loader(".csv", ".tsv")
def load_csv(path: Path):
    with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel_tab if path.suffix.lower() == ".tsv" else csv.excel
        reader = csv.DictReader(f, dialect=dialect)
        for row in reader:
            yield f":{reader.line_num}", {
                str(k).strip(): ("" if v is None else v) for k, v in row.items() if k is not None
            }


# ---------------------------------------------------------------- yaml
def _yaml():
    try:
        import yaml  # PyYAML, MIT license
        return yaml
    except ImportError as exc:
        raise LoaderError("PyYAML is required for .yaml/.yml files: pip install pyyaml") from exc


@register_loader(".yaml", ".yml")
def load_yaml(path: Path):
    docs = [d for d in _yaml().safe_load_all(_text(path)) if d is not None]
    data: Any = docs[0] if len(docs) == 1 else docs
    yield from _iter_data(data)


def load_structured(path: Path) -> Any:
    """Whole-file parse (json/yaml/csv) for config-like files: meta, dependency map."""
    ext = path.suffix.lower()
    if ext == ".json":
        return json.loads(_text(path))
    if ext in (".yaml", ".yml"):
        docs = [d for d in _yaml().safe_load_all(_text(path)) if d is not None]
        return docs[0] if len(docs) == 1 else docs
    if ext in (".csv", ".tsv"):
        return [p for _, p in load_csv(path)]
    if ext in (".jsonl", ".ndjson"):
        return [p for _, p in load_jsonl(path)]
    raise LoaderError(f"cannot parse {path.name} as structured data")


# ---------------------------------------------------------------- plain-text logs
_TS_RE = re.compile(
    r"^\s*\[?(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\s*(?:Z|UTC|[+-]\d{2}:?\d{2})?)\]?[\s,:|\-]*")
_LEVEL_RE = re.compile(
    r"^\[?\b(DEBUG|TRACE|INFO|NOTICE|WARN(?:ING)?|ERROR|ERR|CRITICAL|CRIT|FATAL|SEVERE)\b\]?[\s:|\-]*",
    re.I)
_BRACKET_RE = re.compile(r"^\[([^\]]{1,80})\][\s:|\-]*")
_COMP_RE = re.compile(r"^([A-Za-z_][\w.\-/]*)\s*(?:[:|]|\s-)\s+")
MAX_CONTINUATION_LINES = 200


def _looks_like_component(tok: str) -> bool:
    # colon-style "name: message" only counts when it looks like an identifier
    return any(c in tok for c in "._-/")


def parse_log_header(line: str) -> dict | None:
    """Parse '<ts> [LEVEL] [component] message'; None when the line has no leading timestamp."""
    m = _TS_RE.match(line)
    if not m:
        return None
    ts, rest = m.group(1).strip(), line[m.end():]
    level = component = ""
    for _ in range(3):
        rest = rest.lstrip()
        m = _LEVEL_RE.match(rest)
        if m and not level:
            level, rest = m.group(1).upper(), rest[m.end():]
            continue
        m = _BRACKET_RE.match(rest)
        if m:
            tok = m.group(1).strip()
            if not component and not tok.isdigit():
                component, rest = tok, rest[m.end():]
                continue
            break
        m = _COMP_RE.match(rest)
        if m and not component and _looks_like_component(m.group(1)):
            component, rest = m.group(1), rest[m.end():]
            continue
        break
    return {"timestamp": ts, "severity": level, "component": component, "message": rest.strip()}


def _json_line(line: str) -> dict | None:
    s = line.lstrip()
    if s.startswith("{") and s.rstrip().endswith("}"):
        try:
            obj = json.loads(s)
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None
    return None


@register_loader(".log", ".txt", ".out", ".err", ".syslog")
def load_text_log(path: Path):
    """One record per timestamped line; un-timestamped lines (stack traces) are
    appended to the previous record. JSON lines are parsed as structured records."""
    def loc(start: int, end: int) -> str:
        return f":{start}" if start == end else f":{start}-{end}"

    cur: dict | None = None
    for n, raw_line in enumerate(_lines(path), 1):
        line = raw_line.rstrip("\r\n")
        if not line.strip():
            continue
        payload = _json_line(line)
        has_ts = False
        if payload is None:
            payload = parse_log_header(line)
            has_ts = payload is not None
        if payload is not None:
            if cur:
                yield loc(cur["start"], cur["end"]), cur["payload"]
            cur = {"start": n, "end": n, "payload": payload, "cont": has_ts, "extra": 0}
        elif cur and cur["cont"] and cur["extra"] < MAX_CONTINUATION_LINES:
            cur["payload"]["message"] += "\n" + line.rstrip()
            cur["end"], cur["extra"] = n, cur["extra"] + 1
        else:
            if cur:
                yield loc(cur["start"], cur["end"]), cur["payload"]
            cur = {"start": n, "end": n, "payload": {"message": line.strip()}, "cont": False, "extra": 0}
    if cur:
        yield loc(cur["start"], cur["end"]), cur["payload"]


# ---------------------------------------------------------------- documents (past incidents)
_DATE_LINE = re.compile(r"(?im)^\W*(?:incident\s+)?(?:date|when|occurred)\W*[:|]\s*(\d{4}-\d{2}-\d{2}[^\n|]*)")


@register_loader(".md", ".txt", ".rst", doc=True)
def load_document(path: Path):
    text = _text(path)
    title = next((ln.strip().lstrip("#").strip() for ln in text.splitlines() if ln.strip()), path.stem)
    payload: dict[str, Any] = {"title": title, "message": text}
    m = _DATE_LINE.search(text)
    if m:
        payload["date"] = m.group(1).strip()
    yield "", payload
