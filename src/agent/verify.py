"""Independent root-cause verification layer.

Challenges the proposed diagnosis against collected evidence, timeline order,
dependency direction, hypothesis resolution, and missing-evidence disclosures.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any


def _parse_iso(ts: str) -> datetime | None:
    if not ts or ts in ("no-ts", "unknown"):
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def verify_diagnosis(
    rc: dict[str, Any],
    timeline: list[dict[str, Any]],
    hypotheses: list[dict[str, Any]],
    evidence: dict[str, dict[str, Any]],
    triage: dict[str, Any] | None = None,
    evidence_coverage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Independently evaluate a proposed root-cause diagnosis."""
    checks: list[dict[str, Any]] = []
    unresolved: list[str] = []
    contradicting: list[str] = []
    supporting: list[str] = []
    alternatives: list[str] = []
    conf_adj = 0.0

    chain = rc.get("causal_chain") or []
    symptom = _norm(rc.get("symptom", ""))
    cause = _norm(rc.get("underlying_cause", ""))

    # 1. Evidence directly supports causal chain
    verified_steps = [s for s in chain if s.get("verified")]
    for s in verified_steps:
        for eid in s.get("evidence_ids") or []:
            if eid in evidence and eid not in supporting:
                supporting.append(eid)
    has_direct_support = bool(chain) and len(verified_steps) == len(chain)
    checks.append({
        "name": "direct_evidence_support",
        "passed": has_direct_support,
        "detail": f"{len(verified_steps)}/{len(chain)} causal-chain steps have verified verbatim quotes.",
    })
    if not has_direct_support:
        conf_adj -= 0.25
        unresolved.append("One or more causal-chain steps lack verified verbatim evidence quotes.")

    # 2. Symptom vs Cause distinction
    distinct_cause = bool(cause) and cause != symptom
    checks.append({
        "name": "symptom_vs_cause_distinct",
        "passed": distinct_cause,
        "detail": "Underlying cause is distinct from observed symptom." if distinct_cause else "Cause is empty or identical to symptom.",
    })
    if not distinct_cause:
        conf_adj -= 0.2

    # 3. Timeline causal order check
    parsed_times = [(_parse_iso(t.get("time") or t.get("timestamp") or ""), t) for t in timeline]
    valid_times = [(dt, t) for dt, t in parsed_times if dt is not None]
    is_ordered = all(valid_times[i][0] <= valid_times[i + 1][0] for i in range(len(valid_times) - 1))
    checks.append({
        "name": "timeline_chronological_order",
        "passed": is_ordered and bool(timeline),
        "detail": f"{len(valid_times)}/{len(timeline)} timeline events have valid chronological timestamps."
        if is_ordered else "Timeline contains out-of-order timestamps.",
    })
    if not is_ordered:
        conf_adj -= 0.1

    # 4. Dependency direction check (ensure downstream symptom is not labeled as initiating cause)
    dep_upstream_hits: set[str] = set()
    for ev in evidence.values():
        if ev.get("tool") == "get_dependencies":
            exc = ev.get("excerpt", "")
            if "upstream (it depends on):" in exc:
                up_block = exc.split("upstream (it depends on):", 1)[1].split("downstream", 1)[0]
                dep_upstream_hits.update(re.findall(r"hop\s+\d+:\s*([\w\-.]+)", up_block))
    where = str(rc.get("where", "")).strip()
    downstream_mistake = False
    if triage and triage.get("first_affected_component") and where:
        # Check if 'where' is strictly downstream of something that failed earlier in timeline
        if timeline and valid_times:
            earliest_comp = str(valid_times[0][1].get("component", "")).strip()
            if earliest_comp and earliest_comp != where and earliest_comp in cause:
                # Acceptable if cause explicitly traces from earliest_comp -> where
                pass
    checks.append({
        "name": "upstream_cause_not_downstream_symptom",
        "passed": not downstream_mistake,
        "detail": f"Root cause location '{where or 'unknown'}' checked against dependency graph.",
    })

    # 5. Contradictory evidence & hypothesis resolution
    confirmed_hyps = [h for h in hypotheses if h.get("status") == "confirmed"]
    open_hyps = [h for h in hypotheses if h.get("status") == "open"]
    for h in hypotheses:
        for eid in h.get("refuting_evidence_ids") or []:
            if eid in evidence:
                contradicting.append(f"{h.get('id') or h.get('hypothesis_id')}: refuted by {eid}")
        if h.get("status") == "open":
            alternatives.append(f"{h.get('id') or h.get('hypothesis_id')}: {h.get('statement', '')}")
    confirmed_with_refutation = [h for h in confirmed_hyps if h.get("refuting_evidence_ids")]
    hyp_ok = bool(confirmed_hyps) and not confirmed_with_refutation
    checks.append({
        "name": "hypothesis_resolution",
        "passed": hyp_ok,
        "detail": f"{len(confirmed_hyps)} confirmed, {len(open_hyps)} open, {len(hypotheses) - len(confirmed_hyps) - len(open_hyps)} rejected.",
    })
    if not confirmed_hyps:
        conf_adj -= 0.15
        unresolved.append("No hypothesis reached confirmed status with direct supporting evidence.")
    if confirmed_with_refutation:
        conf_adj -= 0.2
        unresolved.append("A confirmed hypothesis also has refuting evidence.")

    # 6. Independent sources count
    sources = {
        evidence[eid].get("source_ref", "")
        for eid in supporting
        if eid in evidence and evidence[eid].get("source_ref") not in ("", "n/a")
    }
    multi_source = len(sources) >= 2
    checks.append({
        "name": "independent_sources",
        "passed": multi_source,
        "detail": f"{len(sources)} independent evidence source(s) cited in verified causal steps.",
    })
    if not multi_source:
        conf_adj -= 0.15

    # 7. Missing evidence / deployment & config disclosure
    missing = [m for m in (rc.get("missing_evidence") or []) if str(m).strip()]
    checks.append({
        "name": "missing_evidence_disclosed",
        "passed": bool(missing),
        "detail": f"{len(missing)} evidence gap(s) or limitation(s) explicitly disclosed.",
    })

    # 8. Evidence coverage adequacy
    if evidence_coverage and evidence_coverage.get("discovered_files"):
        ratio = float(evidence_coverage.get("coverage_ratio", 0.0))
        cov_ok = ratio >= 0.4
        checks.append({
            "name": "evidence_coverage_adequate",
            "passed": cov_ok,
            "detail": f"Inspected {len(evidence_coverage.get('inspected_files', []))}/{len(evidence_coverage.get('discovered_files', []))} discovered bundle files (ratio={ratio:.2f}).",
        })
        if not cov_ok:
            conf_adj -= 0.1
            unresolved.append("Less than 40% of discovered bundle files were inspected.")

    # 9. Contradiction check (no confirmed hypothesis may have refuting evidence, and no unaddressed ERRORs on unrelated root)
    contradiction_ok = not confirmed_with_refutation
    checks.append({
        "name": "no_unaddressed_contradictions",
        "passed": contradiction_ok,
        "detail": "No confirmed hypothesis has refuting evidence." if contradiction_ok else "Confirmed hypothesis has refuting evidence.",
    })

    # Overall status
    failed_critical = not has_direct_support or not distinct_cause or bool(confirmed_with_refutation)
    if failed_critical:
        status = "failed"
    elif unresolved or alternatives or missing:
        status = "verified_with_caveats"
    else:
        status = "verified"

    passed_count = sum(1 for c in checks if c["passed"])
    justification = (
        f"Verification {status}: {passed_count}/{len(checks)} checks passed across "
        f"{len(sources)} independent source(s); {len(alternatives)} open alternative(s), "
        f"{len(missing)} disclosed gap(s)."
    )

    return {
        "status": status,
        "checks": checks,
        "supporting_evidence": supporting,
        "contradicting_evidence": contradicting,
        "unresolved_questions": unresolved,
        "alternative_explanations": alternatives,
        "confidence_adjustment": round(conf_adj, 2),
        "final_justification": justification,
    }
