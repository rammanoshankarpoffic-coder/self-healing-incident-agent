"""search_past_incidents: keyword relevance search over past incident records (reference data only)."""
from __future__ import annotations

import re

from .base import ToolOutput, tool
from .common import clamp, clip_message, refs_summary
from .normalize import Record, find_field

_STOP = {"the", "and", "for", "with", "has", "was", "not", "are", "from", "this", "that", "into", "than",
         "have", "but", "any", "all", "our", "you", "its", "can", "after", "when", "what"}
_FIELDS = (("root cause", ("root_cause", "rootcause", "cause")),
           ("resolution", ("resolution", "fix", "remediation", "solution")),
           ("impact", ("impact",)))


def _title(r: Record) -> str:
    if isinstance(r.raw, dict):
        v = find_field(r.raw, ("title", "name", "summary", "incident", "id"), 1)
        if v is not None:
            return str(v)
    return r.message.strip().split("\n", 1)[0].lstrip("# ")[:120]


def _snippet(r: Record, terms: list[str]) -> list[str]:
    out: list[str] = []
    if isinstance(r.raw, dict):
        for label, keys in _FIELDS:
            v = find_field(r.raw, keys, 1)
            if v is not None:
                out.append(f"{label}: {clip_message(str(v), 220, 2)}")
    if not out:
        lines = [ln.strip() for ln in r.message.split("\n") if ln.strip()][1:]
        scored = sorted(lines, key=lambda ln: -sum(t in ln.lower() for t in terms))
        out = [clip_message(ln, 220, 1) for ln in scored[:2] if any(t in ln.lower() for t in terms)]
    return out


@tool("search_past_incidents",
      "Keyword search over past incidents / postmortems in the bundle. Returns title, date and the past "
      "root cause / resolution when present. Past incidents are hints, not proof for the current one.",
      {"query": {"type": "string", "description": "symptoms, component, error words"},
       "limit": {"type": "integer", "description": "results (default 5, max 20)"}},
      required=["query"])
def search_past_incidents(bundle, query, limit=5) -> ToolOutput:
    limit = clamp(limit, 1, 20, 5)
    terms = sorted({t for t in re.findall(r"[a-z0-9_]{3,}", str(query).lower()) if t not in _STOP})
    recs = bundle.records("past_incidents")
    if not recs:
        return ToolOutput("search_past_incidents: no past incidents in this bundle.")
    if not terms:
        raise ValueError("query has no usable keywords (3+ letter words)")
    scored = []
    for r in recs:
        text = r.search_text()
        title = _title(r).lower()
        matched = [t for t in terms if t in text]
        if not matched:
            continue
        score = 10 * len(matched) + min(sum(text.count(t) for t in matched), 20) + 5 * sum(t in title for t in matched)
        scored.append((score, r, matched))
    scored.sort(key=lambda x: -x[0])
    if not scored:
        return ToolOutput(f"search_past_incidents: no past incident matches {terms} ({len(recs)} searched).")
    out = [f"search_past_incidents: {len(scored)} match(es) for {terms}, showing {min(limit, len(scored))}"]
    refs = []
    for score, r, matched in scored[:limit]:
        date = r.timestamp or "date unknown"
        out.append(f"[{r.source_ref}] {date} {_title(r)} (matched {len(matched)}/{len(terms)}: {', '.join(matched)})")
        out.extend("    " + s for s in _snippet(r, terms))
        refs.append(r.source_ref)
    return ToolOutput("\n".join(out), refs_summary(refs))
