"""Approval-package renderer (Person C).

Contract:  outputs.render(package, out_dir) writes
    package.json            machine-readable approval package
    report.html             single static human-readable report (no external resources, no JS)
    trace.jsonl             step-by-step reasoning trace
    trace.html              readable view of the trace
    usage_declaration.json/.md   (only if package.usage is set)

Everything written is passed through the sanitizer first, so secrets / personal data are
masked in EVERY output. The renderer also refuses to write a package whose status is not
"pending_human_decision" or whose recommendation is not "NOT APPLIED".
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Union

from jinja2 import Environment, FileSystemLoader

from src.outputs.usage import declaration_markdown
from src.safety.trace import _mask as mask_obj      # recursive sanitizer (masks values and secret-named keys)
from src.safety.trace import read_trace
from src.schemas.models import ApprovalPackage

_TEMPLATES = Path(__file__).parent / "templates"


def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(str(_TEMPLATES)), autoescape=True,
                      trim_blocks=True, lstrip_blocks=True)
    env.tests["url"] = lambda s: isinstance(s, str) and s.startswith(("http://", "https://"))
    return env


def _write(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _check_invariants(data: dict) -> None:
    if data.get("status") != "pending_human_decision":
        raise ValueError("refusing to render: package status must be 'pending_human_decision'")
    rec = data.get("recommendation")
    if rec and rec.get("applied_status") != "NOT APPLIED":
        raise ValueError("refusing to render: recommendation must be labelled 'NOT APPLIED'")


def _conf_level(conf: Optional[float]) -> str:
    if conf is None:
        return "unknown"
    return "high" if conf >= 0.75 else ("medium" if conf >= 0.5 else "low")


def _brief(event: dict) -> str:
    for key in ("summary", "message", "tool", "statement", "hypothesis_id", "id", "name"):
        if event.get(key):
            return str(event[key])[:120]
    return ""


def _pretty_time(value: str) -> str:
    """'2026-12-22T09:07:44.509201+00:00' -> '22 Dec 2026, 09:07 UTC' (falls back to the raw text)."""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M UTC")


def render(package: Union[ApprovalPackage, dict], out_dir: Union[str, os.PathLike],
           trace_path: Optional[Union[str, os.PathLike]] = None,
           validation_problems: Optional[list] = None) -> dict:
    """Write all outputs into out_dir and return {name: path}."""
    pkg = package if isinstance(package, ApprovalPackage) else ApprovalPackage.model_validate(package)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    data = mask_obj(pkg.model_dump(mode="json"))
    _check_invariants(data)

    env = _env()
    paths: dict = {}

    # ---- trace (read first: it may live in out_dir itself) -------------------------
    src_trace = Path(trace_path) if trace_path else out / "trace.jsonl"
    events = [mask_obj(e) for e in read_trace(src_trace)]
    _write(out / "trace.jsonl", "".join(json.dumps(e, ensure_ascii=False, default=str) + "\n" for e in events))
    paths["trace_jsonl"] = str(out / "trace.jsonl")

    counts: dict = {}
    for e in events:
        counts[e.get("type", "event")] = counts.get(e.get("type", "event"), 0) + 1
    rows = []
    for e in events:
        rest = {k: v for k, v in e.items() if k not in ("seq", "ts", "type", "incident_id")}
        rows.append({"seq": e.get("seq"), "ts": e.get("ts", ""), "type": e.get("type", "event"),
                     "brief": _brief(e), "detail": json.dumps(rest, indent=2, ensure_ascii=False, default=str)})
    _write(out / "trace.html", env.get_template("trace.html").render(
        incident_id=data["incident"]["incident_id"], rows=rows, counts=counts, total=len(events)))
    paths["trace_html"] = str(out / "trace.html")

    # ---- package.json ---------------------------------------------------------------
    _write(out / "package.json", json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    paths["package_json"] = str(out / "package.json")

    # ---- report.html ----------------------------------------------------------------
    conf = data["root_cause"]["confidence"] if data.get("root_cause") else None
    flags = list(dict.fromkeys(
        list(data.get("injection_flags") or []) +
        [f for ev in data.get("evidence") or [] for f in ev.get("injection_flags") or []]))
    ctx = {
        "p": data,
        "conf": conf,
        "conf_pct": None if conf is None else int(round(conf * 100)),
        "conf_level": _conf_level(conf),
        "flags": flags,
        "problems": mask_obj(list(validation_problems or [])),
        "generated": _pretty_time(data["created_at"]) if data.get("created_at") else datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC"),
        "event_count": len(events),
        "timeline": sorted(data.get("timeline") or [], key=lambda t: t.get("timestamp", "")),
    }
    _write(out / "report.html", env.get_template("report.html").render(**ctx))
    paths["report_html"] = str(out / "report.html")

    # ---- usage declaration ----------------------------------------------------------
    if data.get("usage"):
        _write(out / "usage_declaration.json", json.dumps(data["usage"], indent=2, ensure_ascii=False) + "\n")
        _write(out / "usage_declaration.md", declaration_markdown(data["usage"]))
        paths["usage_json"] = str(out / "usage_declaration.json")
        paths["usage_md"] = str(out / "usage_declaration.md")
    return paths
