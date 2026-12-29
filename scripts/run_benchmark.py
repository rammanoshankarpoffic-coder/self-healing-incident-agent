"""Repeatable multi-incident benchmark runner for IncidentIQ.

Runs the agent on isolated incident bundles, evaluates outputs with
validate_outputs() and verify_diagnosis(), compares against expected_answer.json
post-run (when present, never exposed to the agent), and writes
benchmark_results.json.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent import deps
from src.agent.assemble import assemble
from src.agent.llm import USAGE
from src.agent.orchestrator import investigate
from src.agent.recommend import recommend
from src.outputs import UsageTracker
from src.safety.validator import validate_outputs


def _eval_case(bundle_dir: Path, out_dir: Path) -> dict[str, Any]:
    tracker = UsageTracker(seed=int(os.getenv("LLM_SEED", "42"))).start()
    r = investigate(str(bundle_dir), "", str(out_dir), event_callback=None)
    try:
        r["recommendation"] = recommend(r)
        r["usage"].update(USAGE.as_dict())
    except Exception as exc:
        r["recommendation_error"] = str(exc)
    pkg, warnings = assemble(r, bundle_dir.name, str(out_dir), tracker)
    val = validate_outputs(out_dir)

    exp_path = bundle_dir / "expected_answer.json"
    gt_eval: dict[str, Any] = {"available": False}
    if exp_path.exists():
        exp = json.loads(exp_path.read_text(encoding="utf-8"))
        gt_eval["available"] = True
        exp_comp = str(exp.get("first_affected_component") or exp.get("component") or "").lower()
        got_comp = pkg.incident.first_affected_component.lower()
        gt_eval["component_match"] = bool(exp_comp and (exp_comp in got_comp or got_comp in exp_comp))
        exp_domain = str(exp.get("failure_domain") or "").lower()
        gt_eval["domain_match"] = (exp_domain == pkg.incident.failure_domain.lower()) if exp_domain else None

    hyps = pkg.hypotheses
    with_ev = sum(1 for h in hyps if h.supporting_evidence_ids or h.refuting_evidence_ids)
    cov = r.get("evidence_coverage") or {}
    tm = r.get("tool_metrics") or []
    return {
        "bundle": bundle_dir.relative_to(ROOT).as_posix(),
        "out_dir": out_dir.relative_to(ROOT).as_posix(),
        "validation_passed": val["passed"],
        "first_affected_component": pkg.incident.first_affected_component,
        "failure_domain": pkg.incident.failure_domain,
        "root_cause": pkg.root_cause.cause if pkg.root_cause else "",
        "confidence": pkg.root_cause.confidence if pkg.root_cause else None,
        "verification_status": (r.get("verification") or {}).get("status"),
        "evidence_count": len(pkg.evidence),
        "coverage_ratio": cov.get("coverage_ratio"),
        "hypotheses_with_evidence": f"{with_ev}/{len(hyps)}",
        "timeline_distinct_components": len({t.component for t in pkg.timeline}),
        "tool_calls": len(tm),
        "failed_tool_calls": sum(1 for m in tm if not m.get("success")),
        "validation_errors_count": cov.get("validation_errors_count", 0),
        "wall_clock_seconds": pkg.usage.wall_clock_seconds if pkg.usage else None,
        "ground_truth_eval": gt_eval,
        "warnings": warnings,
    }


def main() -> None:
    out_root = ROOT / "verification" / "antigravity_improved_04"
    out_root.mkdir(parents=True, exist_ok=True)
    cases = [
        ("BENCH-HARD-001", ROOT / "verification" / "BENCH-HARD-001", out_root),
        ("inc_001_extract_schedule_shift", ROOT / "sample_incidents" / "inc_001_extract_schedule_shift", out_root / "cases" / "inc_001"),
        ("inc_002_payments_schema_rename", ROOT / "sample_incidents" / "inc_002_payments_schema_rename", out_root / "cases" / "inc_002"),
        ("inc_005_service_account_403", ROOT / "sample_incidents" / "inc_005_service_account_403", out_root / "cases" / "inc_005"),
    ]
    results = []
    for name, bdir, odir in cases:
        if bdir.exists():
            print(f"[benchmark] Running {name}...")
            results.append(_eval_case(bdir, odir))

    summary = {
        "total_cases": len(results),
        "validation_passed_count": sum(1 for r in results if r["validation_passed"]),
        "cases": results,
    }
    (out_root / "benchmark_results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    if results:
        (out_root / "verification_results.json").write_text(
            json.dumps(validate_outputs(out_root), indent=2), encoding="utf-8"
        )
        (out_root / "model_usage.json").write_text(json.dumps(USAGE.as_dict(), indent=2), encoding="utf-8")
    print(f"[benchmark] Done. Saved to {out_root / 'benchmark_results.json'}")


if __name__ == "__main__":
    main()
