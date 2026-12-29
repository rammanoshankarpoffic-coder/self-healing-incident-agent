"""Turn the agent's result dict into C's ApprovalPackage and render it.
Level 1: no recommendation yet (recommendation=None). Status is always
pending_human_decision (the model enforces it)."""
from datetime import datetime, timezone
from typing import get_args

from . import deps
from src.schemas.models import (ApprovalPackage, Incident, Severity,
                                Hypothesis, TimelineEvent)

DOMAINS = ["data_pipeline", "schema_or_contract_change", "sql_or_transformation",
           "gcp_service", "auth_permissions_connectivity",
           "infrastructure_or_config_change", "api_failure_or_rate_limit",
           "data_quality_or_source_data", "framework_or_application_code",
           "other_unclassified"]

# keyword rules, checked in order (generic, not tied to any incident)
DOMAIN_RULES = [
    ("schema_or_contract_change", ["schema", "contract"]),
    ("sql_or_transformation", ["sql", "transform"]),
    ("gcp_service", ["gcp", "cloud"]),
    ("auth_permissions_connectivity", ["auth", "permission", "connectiv", "iam"]),
    ("infrastructure_or_config_change", ["infra", "config", "deploy"]),
    ("api_failure_or_rate_limit", ["api", "rate", "dependency"]),
    ("data_quality_or_source_data", ["quality", "source"]),
    ("framework_or_application_code", ["app_code", "application", "framework", "code"]),
    ("data_pipeline", ["pipeline"]),
]
SEVERITY = {"p1": "critical", "p2": "high", "p3": "medium", "p4": "low"}


def map_domain(text: str) -> str:
    t = (text or "").lower()
    if t in DOMAINS:
        return t
    for domain, keys in DOMAIN_RULES:
        if any(k in t for k in keys):
            return domain
    return "other_unclassified"


def map_severity(text: str) -> str:
    t = (text or "").strip().lower()
    if t in ("low", "medium", "high", "critical"):
        return t
    return SEVERITY.get(t[:2], "medium")


def _literals(tp) -> list:
    out = []
    for a in get_args(tp):
        out += _literals(a) if get_args(a) else [a]
    return [o for o in out if isinstance(o, str)]


def map_hyp_status(value: str) -> str:
    options = _literals(Hypothesis.model_fields["status"].annotation)
    v = (value or "open").lower()
    if not options:
        return v
    wanted = {"confirmed": ("confirm", "support"),
              "rejected": ("reject", "refut", "disprov")}.get(v, ("open", "investig", "pending"))
    for w in wanted:
        for o in options:
            if o.lower().startswith(w):
                return o
    return options[0]


def _ledger_evidence() -> list:
    led = getattr(deps, "_ledger", None)
    if led is not None and hasattr(led, "get_ledger"):
        return led.get_ledger().export()
    return []

def _make_rec(result: dict):
    """Build the Recommendation model from the agent's dict (advice only, never applied)."""
    rec = result.get("recommendation")
    if not rec:
        return None
    try:
        from src.schemas.models import Recommendation
        return Recommendation(**rec)
    except Exception:
        return None
def assemble(result: dict, incident_id: str, out_dir: str, tracker=None):
    warnings = []
    tri = result.get("incident") or {}
    downstream = result.get("downstream_impact") or {}
    rec_dict = result.get("recommendation") or {}
    component = str(tri.get("first_affected_component") or "unknown")
    observed_symptom = str(tri.get("symptom") or "unknown").strip()
    detection_rationale = (
        f"Initial alert summary: {observed_symptom}. "
        "This describes observed symptoms and does not assert root cause."
    )
    sla_breached = tri.get("sla_breached")
    if sla_breached is None and isinstance(downstream.get("sla_breached"), bool):
        sla_breached = downstream.get("sla_breached")
    if not isinstance(sla_breached, bool):
        sla_breached = None

    blast_radius = list(dict.fromkeys(
        [str(x) for x in (downstream.get("affected_components") or []) if x]
        + [str(x) for x in (tri.get("blast_radius") or []) if x]
        + [str(x) for x in (rec_dict.get("impacted_components") or []) if x]
    ))
    related_alerts = [str(x) for x in (tri.get("related_alert_ids") or []) if x]

    incident = Incident(
        incident_id=incident_id,
        signal_summary=observed_symptom,
        is_real_incident=tri.get("is_real_incident") is not False,
        detection_rationale=detection_rationale,
        related_alert_ids=related_alerts,
        failure_domain=map_domain(tri.get("failure_domain", "")),
        severity=Severity(level=map_severity(tri.get("severity", "")),
                          justification=str(tri.get("severity_justification") or "not provided"),
                          sla_breached=sla_breached),
        first_affected_component=component,
        blast_radius=blast_radius,
    )
    run_started = str(result.get("started_at") or datetime.now(timezone.utc).isoformat())
    run_finished = datetime.now(timezone.utc).isoformat()

    hyps = []
    for h in result.get("hypotheses", []):
        try:
            status = map_hyp_status(h.get("status"))
            closed = status.lower().startswith(("confirm", "reject", "clos", "refut"))
            supporting = [str(e) for e in (h.get("supporting_evidence_ids") or []) if e]
            refuting = [str(e) for e in (h.get("refuting_evidence_ids") or []) if e]
            hyps.append(Hypothesis(
                hypothesis_id=str(h.get("id")),
                statement=str(h.get("statement", "")),
                status=status,
                supporting_evidence_ids=supporting,
                refuting_evidence_ids=refuting,
                opened_at=run_started,
                closed_at=(run_finished if closed else None),
                rationale=str(h.get("reason", "")),
            ))
        except Exception as e:
            warnings.append(f"hypothesis {h.get('id')} skipped: {str(e)[:150]}")

    timeline = []
    for t in result.get("timeline", []):
        try:
            eids = [str(e) for e in (t.get("evidence_ids") or []) if e]
            if not eids and t.get("evidence_id"):
                eids = [str(t.get("evidence_id"))]
            ev_comp = str(t.get("component") or "").strip() or component
            timeline.append(TimelineEvent(
                timestamp=str(t.get("time", "")),
                component=ev_comp,
                description=str(t.get("event", "")),
                evidence_ids=eids,
            ))
        except Exception as e:
            warnings.append(f"timeline event skipped: {str(e)[:150]}")

    rc = result.get("root_cause") or None
    root = deps.to_root_cause(rc) if rc else None

    usage = None
    if tracker is not None:
        try:
            u = result.get("usage", {})
            models = u.get("models") or ["unknown"]
            for i, m in enumerate(models):
                tracker.record_model_call(m, "api", u.get("input_tokens", 0) if i == 0 else 0,
                                          u.get("output_tokens", 0) if i == 0 else 0)
            for e in result.get("evidence", {}).values():
                tracker.record_tool_call(e.get("tool", "tool"))
            usage = tracker.stop_and_declare()
        except Exception as e:
            warnings.append(f"usage declaration failed: {type(e).__name__}: {str(e)[:150]}")

    pkg = ApprovalPackage(
        incident=incident, timeline=timeline, hypotheses=hyps,
        evidence=_ledger_evidence(), root_cause=root, recommendation=_make_rec(result),
        injection_flags=list(result.get("injection_flags", [])), usage=usage,
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    led = getattr(deps, "_ledger", None)
    pkg_problems = []
    if led is not None and hasattr(led, "validate_package"):
        try:
            pkg_problems = [str(p) for p in led.validate_package(pkg)]
            warnings += [f"package check: {p}" for p in pkg_problems]
        except Exception as e:
            warnings.append(f"validate_package failed: {str(e)[:150]}")

    analysis = {
        "triage_reasoning": tri.get("reasoning", ""),
        "immediate_failure": (rc or {}).get("immediate_failure", ""),
        "earliest_causal_change": (rc or {}).get("earliest_causal_change", ""),
        "confidence_rationale": (rc or {}).get("confidence_rationale", ""),
        "five_whys": (rc or {}).get("five_whys") or [],
        "causal_chain_detail": (rc or {}).get("causal_chain") or [],
        "evidence_correlations": result.get("evidence_correlations") or [],
        "red_herrings": result.get("red_herrings") or [],
        "contributing_factors": result.get("contributing_factors") or [],
        "detection_gaps": result.get("detection_gaps") or [],
        "downstream_impact": downstream,
        "hypotheses_detail": result.get("hypotheses") or [],
        "timeline_detail": result.get("timeline") or [],
        "remediation_plan": result.get("remediation_plan") or {},
        "verification": result.get("verification") or {},
        "tool_metrics": result.get("tool_metrics") or [],
        "evidence_coverage": result.get("evidence_coverage") or {},
        "injection_notes_from_model": result.get("injection_notes_from_model") or [],
    }

    try:
        from src.outputs import render
        try:
            render(pkg, out_dir, validation_problems=pkg_problems, analysis=analysis)
        except TypeError:
            try:
                render(pkg, out_dir, validation_problems=pkg_problems)
            except TypeError:
                render(pkg, out_dir)
    except Exception as e:
        warnings.append(f"render failed: {type(e).__name__}: {str(e)[:300]}")
    return pkg, warnings