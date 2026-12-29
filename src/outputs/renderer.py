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


def _render_markdown(ctx: dict) -> str:
    """Render a 20-section Markdown incident report from the same unified context as report.html."""
    p = ctx["p"]
    inc = p["incident"]
    rc = p.get("root_cause")
    rec = p.get("recommendation")
    a = ctx["analysis"]
    sev = inc.get("severity") or {}
    lines: list[str] = []

    lines.append(f"# Incident Report: {inc['incident_id']}")
    lines.append("")
    lines.append(
        f"**Status:** `{p['status'].upper().replace('_', ' ')}` | "
        f"**Severity:** `{sev.get('level', 'unknown')}` | "
        f"**Domain:** `{inc.get('failure_domain', 'unknown')}` | "
        f"**Generated:** {ctx['generated']}"
    )
    lines.append("")
    lines.append("> Read-only investigation package. No code, configuration, permission, or infrastructure changes have been applied.")
    lines.append("")

    # 1. Executive Summary
    lines.append("## 1. Executive Summary")
    lines.append(f"- **Symptom:** {rc['symptom'] if rc else inc['signal_summary']}")
    lines.append(f"- **Root Cause:** {rc['cause'] if rc else 'No root cause established yet.'}")
    lines.append(f"- **First Affected Component:** `{inc.get('first_affected_component', 'unknown')}`"
                 + (f" (`{rc['where']}`)" if rc and rc.get("where") else ""))
    if ctx["conf"] is not None:
        lines.append(f"- **Confidence:** {ctx['conf_pct']}% ({ctx['conf_level']})")
    if rec:
        lines.append(f"- **Recommended Action:** `{rec['action_type']}` on `{rec['target']}` (`{rec['applied_status']}`)")
    else:
        lines.append("- **Recommended Action:** No recommendation in this package.")
    lines.append("")

    # 2. Incident Overview
    lines.append("## 2. Incident Overview")
    lines.append(f"- **Incident ID:** `{inc['incident_id']}`")
    lines.append(f"- **Real Incident:** {'Yes' if inc.get('is_real_incident', True) else 'No (False Alarm)'}")
    lines.append(f"- **Signal Summary:** {inc['signal_summary']}")
    if inc.get("detection_rationale"):
        lines.append(f"- **Detection Rationale:** {inc['detection_rationale']}")
    if a.get("triage_reasoning"):
        lines.append(f"- **Triage Reasoning:** {a['triage_reasoning']}")
    if inc.get("related_alert_ids"):
        lines.append(f"- **Related Alerts:** {', '.join(inc['related_alert_ids'])}")
    lines.append("")

    # 3. Severity and Impact
    lines.append("## 3. Severity and Impact")
    lines.append(f"- **Severity Level:** `{sev.get('level', 'unknown')}`")
    lines.append(f"- **Justification:** {sev.get('justification', 'not provided')}")
    if sev.get("sla_breached") is not None:
        lines.append(f"- **SLA Breached:** {'Yes' if sev['sla_breached'] else 'No'}")
    lines.append(f"- **Blast Radius:** {', '.join(inc.get('blast_radius') or []) or 'none identified'}")
    lines.append("")

    # 4. Incident Timeline
    lines.append("## 4. Incident Timeline")
    if ctx["timeline"]:
        lines.append("| Time | Component | Event | Evidence |")
        lines.append("|---|---|---|---|")
        for t in ctx["timeline"]:
            eids = ", ".join(t.get("evidence_ids") or []) or "none"
            lines.append(f"| {t.get('timestamp', '')} | `{t.get('component', '')}` | {t.get('description', '')} | {eids} |")
    else:
        lines.append("No timeline recorded.")
    lines.append("")

    # 5. Root Cause Analysis
    lines.append("## 5. Root Cause Analysis")
    if rc:
        lines.append(f"- **Observable Symptom:** {rc['symptom']}")
        if a.get("immediate_failure"):
            lines.append(f"- **Immediate Failure:** {a['immediate_failure']}")
        lines.append(f"- **Underlying Technical Cause:** {rc['cause']}")
        if a.get("earliest_causal_change"):
            lines.append(f"- **Earliest Causal Change:** {a['earliest_causal_change']}")
        lines.append(f"- **Where:** `{rc['where']}`")
        if a.get("five_whys"):
            lines.append("")
            lines.append("### 5-Whys Analysis")
            for idx, w in enumerate(a["five_whys"], 1):
                eids = ", ".join(w.get("evidence_ids") or []) or "none"
                lines.append(f"{idx}. **{w.get('why', 'Why?')}** -> {w.get('answer', '')} (Evidence: {eids})")
    else:
        lines.append("No root cause established yet.")
    lines.append("")

    # 6. Detailed Causal Chain
    lines.append("## 6. Detailed Causal Chain")
    if rc and rc.get("claims"):
        lines.append("| # | Step | Evidence | Verbatim Quote |")
        lines.append("|---|---|---|---|")
        for idx, c in enumerate(rc["claims"], 1):
            eids = ", ".join(c.get("evidence_ids") or []) or "none"
            quote = (c.get("quote") or "").replace("|", "\\|")
            lines.append(f"| {idx} | {c.get('statement', '')} | {eids} | `{quote}` |")
    elif rc and rc.get("causal_chain"):
        for idx, s in enumerate(rc["causal_chain"], 1):
            lines.append(f"{idx}. {s}")
    else:
        lines.append("No causal chain recorded.")
    lines.append("")

    # 7. Evidence Correlation Matrix
    lines.append("## 7. Evidence Correlation Matrix")
    if a.get("evidence_correlations"):
        lines.append("| Sources | Relationship | Causal Significance |")
        lines.append("|---|---|---|")
        for corr in a["evidence_correlations"]:
            srcs = ", ".join(corr.get("sources") or [])
            lines.append(f"| {srcs} | {corr.get('relationship', '')} | {corr.get('causal_significance', '')} |")
    else:
        lines.append("No cross-source correlations explicitly recorded.")
    lines.append("")

    # 8. Hypothesis Analysis
    lines.append("## 8. Hypothesis Analysis")
    if p.get("hypotheses"):
        lines.append("| ID | Status | Statement | Supporting | Refuting | Rationale |")
        lines.append("|---|---|---|---|---|---|")
        for h in p["hypotheses"]:
            sup = ", ".join(h.get("supporting_evidence_ids") or []) or "none"
            ref = ", ".join(h.get("refuting_evidence_ids") or []) or "none"
            lines.append(f"| {h['hypothesis_id']} | `{h['status']}` | {h['statement']} | {sup} | {ref} | {h.get('rationale', '')} |")
    else:
        lines.append("No hypotheses recorded.")
    lines.append("")

    # 9. Supporting Evidence
    lines.append("## 9. Supporting Evidence")
    if p.get("evidence"):
        for e in p["evidence"]:
            flag_txt = " **[CONTAINS INJECTION ATTEMPT]**" if e.get("injection_flags") else ""
            lines.append(f"### {e['evidence_id']} (`{e['tool']}` - `{e['source_ref']}` @ {e['timestamp']}){flag_txt}")
            lines.append("```text")
            lines.append(e["excerpt"])
            lines.append("```")
    else:
        lines.append("No evidence recorded.")
    lines.append("")

    # 10. Contradictory Evidence & Red Herrings
    lines.append("## 10. Contradictory Evidence & Red Herrings")
    if ctx["contradictory_items"] or a.get("red_herrings"):
        for item in ctx["contradictory_items"]:
            lines.append(f"- **Refutes {item['hypothesis_id']}:** Evidence `{', '.join(item['refuting_evidence_ids'])}` — {item['rationale']}")
        for rh in a.get("red_herrings") or []:
            lines.append(f"- **Red Herring ({rh.get('evidence_id', 'n/a')}):** {rh.get('event', '')} — {rh.get('why_unrelated', '')}")
    else:
        lines.append("No contradictory evidence or red herrings identified.")
    lines.append("")

    # 11. Downstream Impact Analysis
    lines.append("## 11. Downstream Impact Analysis")
    di = a.get("downstream_impact") or {}
    if di.get("impact_summary") or inc.get("blast_radius"):
        if di.get("impact_summary"):
            lines.append(f"- **Summary:** {di['impact_summary']}")
        lines.append(f"- **Affected Components:** {', '.join(inc.get('blast_radius') or []) or 'none identified'}")
    else:
        lines.append("No downstream impact details recorded.")
    lines.append("")

    # 12. Detection Gap Analysis
    lines.append("## 12. Detection Gap Analysis")
    if a.get("detection_gaps"):
        lines.append("| Gap | Category | Basis | Evidence | Recommendation |")
        lines.append("|---|---|---|---|---|")
        for g in a["detection_gaps"]:
            eids = ", ".join(g.get("evidence_ids") or []) or "none"
            lines.append(f"| {g.get('gap', '')} | {g.get('category', '')} | {g.get('confirmed_or_inferred', 'inferred')} | {eids} | {g.get('recommendation', '')} |")
    else:
        lines.append("No detection gaps explicitly recorded.")
    lines.append("")

    # 13. Contributing Factors
    lines.append("## 13. Contributing Factors")
    if a.get("contributing_factors"):
        for cf in a["contributing_factors"]:
            lines.append(f"- {cf}")
    else:
        lines.append("None identified beyond the primary root cause.")
    lines.append("")

    # 14-17. Remediation Sections
    plan = a.get("remediation_plan") or {}

    def _emit_plan_items(title: str, key: str, fallback: str) -> None:
        lines.append(title)
        items = plan.get(key) or []
        if items:
            for it in items:
                if isinstance(it, dict):
                    lines.append(f"- **[{it.get('priority', 'P1')}] {it.get('action', '')}** (`{it.get('status', 'PROPOSED (NOT APPLIED)')}`)")
                    if it.get("reason"):
                        lines.append(f"  - *Reason:* {it['reason']}")
                    if it.get("expected_outcome"):
                        lines.append(f"  - *Expected outcome:* {it['expected_outcome']}")
                    if it.get("validation_method"):
                        lines.append(f"  - *Validation:* {it['validation_method']}")
                    if it.get("risks"):
                        lines.append(f"  - *Risks:* {it['risks']}")
                else:
                    lines.append(f"- {it}")
        elif fallback:
            lines.append(fallback)
        else:
            lines.append("None specified.")
        lines.append("")

    _emit_plan_items("## 14. Immediate Mitigation", "immediate_mitigation",
                     f"- Proposed containment/mitigation (NOT APPLIED): {rec['proposed_change']}" if rec else "")
    _emit_plan_items("## 15. Permanent Remediation", "permanent_fix",
                     f"- **{rec['action_type']}** on `{rec['target']}` (`{rec['applied_status']}`): {rec['proposed_change']}" if rec else "")
    _emit_plan_items("## 16. Preventive Actions", "preventive_controls",
                     "\n".join(f"- Monitoring: {m.get('action', m) if isinstance(m, dict) else m}" for m in (plan.get("monitoring_improvements") or [])) if plan.get("monitoring_improvements") else "")
    if plan.get("monitoring_improvements") and plan.get("preventive_controls"):
        lines.append("### Monitoring Improvements")
        for m in plan["monitoring_improvements"]:
            lines.append(f"- {m.get('action', m) if isinstance(m, dict) else m}")
        lines.append("")

    lines.append("## 17. Validation and Regression Testing")
    if rec:
        lines.append(f"- **Validation Approach:** {rec.get('validation_approach') or 'not provided'}")
        lines.append(f"- **Rollback Strategy:** {rec.get('rollback') or 'not provided'}")
        if rec.get("risks"):
            lines.append("- **Operational Risks:** " + "; ".join(rec["risks"]))
    for key_lbl, key in (("Regression Tests", "regression_tests"), ("Verification Procedure", "verification_procedure")):
        if plan.get(key):
            lines.append(f"- **{key_lbl}:**")
            for it in plan[key]:
                lines.append(f"  - {it.get('action', it) if isinstance(it, dict) else it}")
    if not rec and not plan:
        lines.append("No validation or regression tests specified.")
    lines.append("")

    # 18. Confidence Assessment
    lines.append("## 18. Confidence Assessment")
    if ctx["conf"] is not None:
        lines.append(f"- **Calibrated Confidence:** {ctx['conf_pct']}% ({ctx['conf_level']})")
        if a.get("confidence_rationale"):
            lines.append(f"- **Calibration Rationale:** {a['confidence_rationale']}")
    else:
        lines.append("Not assessed.")
    if ctx["problems"]:
        lines.append("- **Ledger Validation Warnings:** " + "; ".join(ctx["problems"]))
    lines.append("")

    # 19. Missing Evidence and Limitations
    lines.append("## 19. Missing Evidence and Limitations")
    if rc and rc.get("missing_evidence"):
        for m in rc["missing_evidence"]:
            lines.append(f"- {m}")
    else:
        lines.append("None listed.")
    lines.append("")

    # 20. Security and Prompt-Injection Findings
    lines.append("## 20. Security and Prompt-Injection Findings")
    if ctx["flags"]:
        lines.append(f"**Untrusted-data warning:** {len(ctx['flags'])} prompt-injection pattern(s) detected in source data. All were treated strictly as untrusted data and ignored.")
        for f in ctx["flags"]:
            lines.append(f"- `{f}`")
    else:
        lines.append("No prompt-injection patterns detected in collected evidence.")
    if a.get("injection_notes_from_model"):
        for n in a["injection_notes_from_model"]:
            lines.append(f"- *Model note:* {n}")
    lines.append("")

    # 21. Independent Root-Cause Verification
    ver = a.get("verification") or {}
    lines.append("## 21. Independent Root-Cause Verification")
    if ver:
        lines.append(f"- **Verification Status:** `{ver.get('status', 'unknown')}`")
        lines.append(f"- **Justification:** {ver.get('final_justification', '')}")
        for chk in ver.get("checks") or []:
            lines.append(f"  - [{'PASS' if chk.get('passed') else 'FAIL'}] `{chk.get('name')}`: {chk.get('detail')}")
        if ver.get("unresolved_questions"):
            lines.append("- **Unresolved Questions:** " + "; ".join(ver["unresolved_questions"]))
        if ver.get("alternative_explanations"):
            lines.append("- **Open Alternative Explanations:** " + "; ".join(ver["alternative_explanations"]))
    else:
        lines.append("Independent verification details not attached.")
    lines.append("")

    # 22. Model & Tool Execution Summary
    lines.append("## 22. Model & Tool Execution Summary")
    usage = p.get("usage") or {}
    if usage:
        lines.append(f"- **Input Tokens:** {usage.get('input_tokens', 0)} | **Output Tokens:** {usage.get('output_tokens', 0)} | **Tool Calls:** {usage.get('tool_calls', 0)} | **Wall Clock:** {usage.get('wall_clock_seconds', 0)}s")
    cov = a.get("evidence_coverage") or {}
    if cov.get("discovered_files"):
        lines.append(f"- **Evidence Coverage:** {len(cov.get('inspected_files', []))}/{len(cov['discovered_files'])} discovered files inspected ({int(round((cov.get('coverage_ratio', 0)) * 100))}%)")
        for sk in cov.get("skipped_files") or []:
            lines.append(f"  - *Skipped* `{sk.get('file')}`: {sk.get('reason')}")
    tm = a.get("tool_metrics") or []
    if tm:
        lines.append("| Tool | Status | Duration (ms) | Evidence |")
        lines.append("|---|---|---|---|")
        for m in tm:
            lines.append(f"| `{m.get('tool')}` | {'OK' if m.get('success') else 'FAIL'} | {m.get('duration_ms', 0)} | {m.get('evidence_id') or m.get('error', '—')} |")
    lines.append("")
    return "\n".join(lines)


def render(package: Union[ApprovalPackage, dict], out_dir: Union[str, os.PathLike],
           trace_path: Optional[Union[str, os.PathLike]] = None,
           validation_problems: Optional[list] = None,
           analysis: Optional[dict] = None) -> dict:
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

    # ---- report.html & report.md ----------------------------------------------------
    conf = data["root_cause"]["confidence"] if data.get("root_cause") else None
    flags = list(dict.fromkeys(
        list(data.get("injection_flags") or []) +
        [f for ev in data.get("evidence") or [] for f in ev.get("injection_flags") or []]))
    safe_analysis = mask_obj(dict(analysis or {}))
    contradictory_items = [
        h for h in (data.get("hypotheses") or [])
        if h.get("refuting_evidence_ids")
    ]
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
        "analysis": safe_analysis,
        "contradictory_items": contradictory_items,
    }
    _write(out / "report.html", env.get_template("report.html").render(**ctx))
    paths["report_html"] = str(out / "report.html")

    _write(out / "report.md", _render_markdown(ctx))
    paths["report_md"] = str(out / "report.md")

    # ---- usage declaration ----------------------------------------------------------
    if data.get("usage"):
        _write(out / "usage_declaration.json", json.dumps(data["usage"], indent=2, ensure_ascii=False) + "\n")
        _write(out / "usage_declaration.md", declaration_markdown(data["usage"]))
        paths["usage_json"] = str(out / "usage_declaration.json")
        paths["usage_md"] = str(out / "usage_declaration.md")
    return paths
