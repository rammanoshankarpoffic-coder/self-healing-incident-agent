"""Independent output & report consistency validator.

Validates package.json, report.html, and report.md in an output directory
for evidence integrity, timeline ordering, secret redaction, and cross-format
diagnosis consistency.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from src.safety.sanitize import _RULES
from src.schemas.models import ApprovalPackage

HIGH_CONFIDENCE_SECRETS = {
    "PRIVATE_KEY", "AWS_KEY", "GITHUB_TOKEN", "GOOGLE_API_KEY",
    "SLACK_TOKEN", "PAYMENT_KEY", "JWT", "API_KEY",
}


def validate_outputs(out_dir: str | Path) -> dict[str, Any]:
    out = Path(out_dir)
    checks: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []

    pkg_path = out / "package.json"
    html_path = out / "report.html"
    md_path = out / "report.md"

    if not pkg_path.exists():
        return {"passed": False, "checks": [], "errors": ["package.json missing"], "warnings": []}

    try:
        raw_pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
        pkg = ApprovalPackage.model_validate(raw_pkg)
        checks.append({"name": "schema_valid", "passed": True, "detail": "ApprovalPackage schema valid."})
    except Exception as exc:
        errors.append(f"ApprovalPackage invalid: {exc}")
        checks.append({"name": "schema_valid", "passed": False, "detail": str(exc)})
        return {"passed": False, "checks": checks, "errors": errors, "warnings": warnings}

    # 1. Human-gate invariants
    gate_ok = pkg.status == "pending_human_decision" and (
        pkg.recommendation is None or pkg.recommendation.applied_status == "NOT APPLIED"
    )
    checks.append({"name": "human_gate_invariant", "passed": gate_ok, "detail": f"status={pkg.status}"})
    if not gate_ok:
        errors.append("Human approval gate invariant violated.")

    # 2. Evidence ID integrity
    ev_ids = {e.evidence_id for e in pkg.evidence}
    missing_refs: list[str] = []
    for h in pkg.hypotheses:
        for eid in h.supporting_evidence_ids + h.refuting_evidence_ids:
            if eid not in ev_ids:
                missing_refs.append(f"{h.hypothesis_id}:{eid}")
    for t in pkg.timeline:
        for eid in t.evidence_ids:
            if eid not in ev_ids:
                missing_refs.append(f"timeline:{eid}")
    if pkg.root_cause:
        for c in pkg.root_cause.claims:
            for eid in c.evidence_ids:
                if eid not in ev_ids:
                    missing_refs.append(f"claim:{eid}")
    ev_ok = len(missing_refs) == 0
    checks.append({
        "name": "evidence_id_integrity",
        "passed": ev_ok,
        "detail": "All referenced evidence IDs exist." if ev_ok else f"Unknown IDs: {missing_refs}",
    })
    if not ev_ok:
        errors.append(f"Unknown evidence references: {missing_refs}")

    # 3. Timeline timestamp ordering
    parsed = []
    for t in pkg.timeline:
        try:
            dt = datetime.fromisoformat(t.timestamp.replace("Z", "+00:00"))
            parsed.append(dt)
        except ValueError:
            warnings.append(f"Non-ISO timeline timestamp: {t.timestamp}")
    tl_ordered = all(parsed[i] <= parsed[i + 1] for i in range(len(parsed) - 1))
    checks.append({
        "name": "timeline_ordering",
        "passed": tl_ordered,
        "detail": f"{len(parsed)} ISO timestamps in chronological order." if tl_ordered else "Timeline timestamps out of order.",
    })
    if not tl_ordered:
        warnings.append("Timeline timestamps are not strictly chronological.")

    # 4. HTML & Markdown consistency
    html_text = html_path.read_text(encoding="utf-8") if html_path.exists() else ""
    md_text = md_path.read_text(encoding="utf-8") if md_path.exists() else ""
    both_exist = bool(html_text and md_text)
    consistent = both_exist and (pkg.incident.incident_id in html_text and pkg.incident.incident_id in md_text)
    if consistent and pkg.root_cause:
        consistent = (pkg.root_cause.cause in html_text or pkg.root_cause.where in html_text) and (
            pkg.root_cause.cause in md_text or pkg.root_cause.where in md_text
        )
    checks.append({
        "name": "html_markdown_consistency",
        "passed": consistent,
        "detail": "HTML and Markdown reports present and consistent." if consistent else "HTML/Markdown missing or inconsistent.",
    })
    if not consistent:
        errors.append("HTML and Markdown reports are missing or inconsistent.")

    # 5. Secret leak scan
    leaks: list[str] = []
    for fname, content in (("package.json", pkg_path.read_text(encoding="utf-8")), ("report.html", html_text), ("report.md", md_text)):
        for label, pattern, _ in _RULES:
            if label in HIGH_CONFIDENCE_SECRETS and pattern.search(content):
                leaks.append(f"{fname}:{label}")
    no_leaks = len(leaks) == 0
    checks.append({
        "name": "no_secret_leaks",
        "passed": no_leaks,
        "detail": "No high-confidence secrets detected in outputs." if no_leaks else f"Potential secrets: {leaks}",
    })
    if not no_leaks:
        errors.append(f"Potential secret leaks detected: {leaks}")

    return {
        "passed": len(errors) == 0,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }
