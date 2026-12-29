"""Safe human decision audit log for IncidentIQ.

Records explicit human decisions (approve, reject, request_more_investigation)
in <out_dir>/human_decisions.json without mutating ApprovalPackage.status or
applying any remediation to external systems.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.safety.trace import _mask as mask_obj

ALLOWED_DECISIONS = ("approve", "reject", "request_more_investigation")


def load_decision_record(out_dir: str | Path) -> dict[str, Any]:
    path = Path(out_dir) / "human_decisions.json"
    if not path.exists():
        return {
            "package_status": "pending_human_decision",
            "applied_status": "NOT APPLIED",
            "latest_decision": None,
            "audit_history": [],
        }
    return json.loads(path.read_text(encoding="utf-8"))


def record_human_decision(
    out_dir: str | Path,
    decision: str,
    reviewer: str = "human_operator",
    reason: str = "",
    additional_investigation_details: str = "",
) -> dict[str, Any]:
    dec = str(decision or "").strip().lower()
    if dec not in ALLOWED_DECISIONS:
        raise ValueError(f"Invalid decision {decision!r}; must be one of {ALLOWED_DECISIONS}")

    reason_clean = str(reason or "").strip()
    if not reason_clean:
        raise ValueError("Decision reason is required.")

    details_clean = str(additional_investigation_details or "").strip()
    if dec == "request_more_investigation" and not details_clean:
        raise ValueError("additional_investigation_details is required when requesting more investigation.")

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    record = load_decision_record(out)

    entry = mask_obj({
        "seq": len(record["audit_history"]) + 1,
        "decision": dec,
        "reviewer": str(reviewer or "human_operator").strip() or "human_operator",
        "reason": reason_clean,
        "additional_investigation_details": details_clean,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "package_status": "pending_human_decision",
        "applied_status": "NOT APPLIED",
    })
    record["package_status"] = "pending_human_decision"
    record["applied_status"] = "NOT APPLIED"
    record["latest_decision"] = entry
    record["audit_history"].append(entry)

    (out / "human_decisions.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return record
