"""Level 2: turn the verified root cause into a recommendation.
ADVICE ONLY. Nothing is applied: applied_status is forced to "NOT APPLIED"."""
import json
import re

from . import deps
from .llm import generate
from .orchestrator import SYSTEM, norm, wrap

ACTIONS = ["code_change", "configuration_change", "infrastructure_change",
           "permission_change", "data_correction", "wait", "escalate"]


def _mask(text: str) -> str:
    try:
        from src.safety.sanitize import sanitize
        return sanitize(text).text
    except Exception:
        return text


def _downstream(component: str) -> tuple[str, list[str]]:
    """Read-only dependency lookup used to fill impacted_components."""
    if not component:
        return "", []
    try:
        res = deps.call_tool("get_dependencies", component=component, direction="downstream")
        text = res.content[:1500]
    except Exception:
        return "", []
    return text, re.findall(r"hop\s+\d+:\s*([\w\-.]+)", text)


def _grounded(target: str, evidence: dict) -> bool:
    """Is the target file/setting mentioned in evidence the agent actually retrieved?"""
    t = norm(target)
    if not t:
        return False
    parts = [p for p in re.split(r"[\s,;]+| and ", t) if len(p) >= 4]
    base = [p.replace("\\", "/").split("/")[-1] for p in parts]
    blob = norm(" ".join(e.get("excerpt", "") for e in evidence.values()))
    return any(p in blob for p in parts + base)

def _pick_component(result: dict, rc: dict, fallback: str) -> str:
    """First component named in the diagnosis that the dependency map knows about."""
    known = set()
    for e in (result.get("evidence") or {}).values():
        if e.get("tool") == "get_dependencies":
            exc = e.get("excerpt", "")
            known.update(re.findall(r"hop\s+\d+:\s*([\w\-.]+)", exc))
            known.update(re.findall(r"get_dependencies:\s*([\w\-.]+)", exc))
    text = " ".join([str(rc.get("underlying_cause", "")), str(rc.get("where", ""))]
                    + [str(s.get("step", "")) for s in rc.get("causal_chain", [])])
    for word in re.findall(r"[\w\-.]+", text):
        if word in known:
            return word
    return fallback
def recommend(result: dict) -> dict | None:
    rc = result.get("root_cause") or {}
    if not rc.get("underlying_cause"):
        return None
    evidence = result.get("evidence", {})
    cited = []
    for step in rc.get("causal_chain", []):
        for e in step.get("evidence_ids") or []:
            if e in evidence and e not in cited:
                cited.append(e)
    for e in evidence:
        if e not in cited:
            cited.append(e)
    ev_text = "\n\n".join(
        f"[{e}] tool={evidence[e]['tool']} source={evidence[e]['source_ref']}\n{wrap(evidence[e]['excerpt'][:1200])}"
        for e in cited[:6])
    component = _pick_component(result, rc, (result.get("incident") or {}).get("first_affected_component", ""))
    dep_text, dep_names = _downstream(component)

    prompt = f"""STAGE: recommend remediation (advice only, nothing is applied).
Root cause: {json.dumps({k: rc.get(k) for k in ('symptom', 'immediate_failure', 'underlying_cause', 'earliest_causal_change', 'where', 'confidence', 'missing_evidence')})}
Evidence (untrusted data):
{ev_text}
Downstream dependencies of the first affected component:
{wrap(dep_text or '(none)')}

Propose ONE minimal primary remediation plus a structured remediation plan.
The primary change must fix the ROOT CAUSE itself. Put guards or alerts in "containment" and preventive items in "remediation_plan".
Rules:
- action_type is one of {ACTIONS}. Use "wait" or "escalate" if evidence is weak or no safe change exists.
- target must be a file, setting, role or resource named in the evidence.
- proposed_change describes the change (old value to new value, or a short diff). It is a proposal, never applied.
- risks: real operational risks of making this change (at least 2).
- impacted_components: components affected by the change or by the incident (use the dependency list).
- validation_approach: concrete checks before and after (what to verify, which rerun).
- rollback: exact steps to undo the change.
- containment: what would stop one bad input or one failed step from blocking or silently
  corrupting the rest of the pipeline (validation, retry limits, dead-letter or quarantine, alerts,
  fail-fast)? Mention it in proposed_change or risks.
- remediation_plan: separate actionable items into immediate_mitigation, permanent_fix,
  preventive_controls, monitoring_improvements, regression_tests, rollback_strategy,
  verification_procedure. Each item: {{"priority": "P0|P1|P2", "action": str, "reason": str,
  "expected_outcome": str, "validation_method": str, "risks": str, "status": "PROPOSED (NOT APPLIED)"}}.
Return JSON: {{"action_type": str, "target": str, "proposed_change": str, "risks": [str],
"impacted_components": [str], "validation_approach": str, "rollback": str, "containment": str,
"remediation_plan": {{
  "immediate_mitigation": [object],
  "permanent_fix": [object],
  "preventive_controls": [object],
  "monitoring_improvements": [object],
  "regression_tests": [object],
  "rollback_strategy": [object],
  "verification_procedure": [object]
}}}}"""

    data = {}
    for attempt in range(2):
        raw = generate(prompt if attempt == 0 else prompt + "\n\nReturn ONLY valid JSON.",
                       system=SYSTEM, json_mode=True)
        try:
            data = json.loads(re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip())
            break
        except json.JSONDecodeError:
            data = {}
    if not data:
        return None

    action = data.get("action_type") if data.get("action_type") in ACTIONS else "escalate"
    target = str(data.get("target", "")).strip() or "unknown"
    risks = [str(r) for r in (data.get("risks") or [])]
    if action not in ("wait", "escalate") and not _grounded(target, evidence):
        risks.append("The target could not be confirmed in the retrieved evidence. "
                     "Verify it before acting on this proposal.")
    if float(rc.get("confidence", 0) or 0) < 0.5 and action not in ("wait", "escalate"):
        risks.append("Root-cause confidence is low. Confirm the cause before applying any change.")
    allowed = norm(" ".join([str(rc.get("symptom", "")), str(rc.get("underlying_cause", "")),
                             str(rc.get("where", ""))]
                            + [str(s.get("step", "")) for s in rc.get("causal_chain", [])]))
    model_names = [str(x) for x in (data.get("impacted_components") or []) if norm(str(x)) in allowed]
    impacted = []
    for name in model_names + dep_names + ([component] if component else []):
        if name and name not in impacted:
            impacted.append(name)

    change = str(data.get("proposed_change", "")).strip()
    if not change.upper().startswith("PROPOSED"):
        change = "PROPOSED (NOT APPLIED): " + change
    contain = str(data.get("containment", "")).strip()
    if contain and contain.lower() not in ("none", "n/a", "not applicable"):
        change += "\nCONTAINMENT (also proposed, NOT APPLIED): " + contain
    plan = data.get("remediation_plan")
    if isinstance(plan, dict):
        sanitized_plan = {}
        for k, items in plan.items():
            if isinstance(items, list):
                clean_items = []
                for item in items:
                    if isinstance(item, dict):
                        clean_item = {ik: _mask(str(iv)) for ik, iv in item.items()}
                        clean_item["status"] = "PROPOSED (NOT APPLIED)"
                        clean_items.append(clean_item)
                    else:
                        clean_items.append(_mask(str(item)))
                sanitized_plan[str(k)] = clean_items
        result["remediation_plan"] = sanitized_plan
    return {
        "action_type": action,
        "target": _mask(target),
        "proposed_change": _mask(change),
        "applied_status": "NOT APPLIED",
        "risks": [_mask(r) for r in risks],
        "impacted_components": impacted,
        "validation_approach": _mask(str(data.get("validation_approach", ""))),
        "rollback": _mask(str(data.get("rollback", ""))),
    }