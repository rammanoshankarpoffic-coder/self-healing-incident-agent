import json
import threading
import urllib.error
import urllib.request

import pytest

from src.schemas.models import ApprovalPackage, Incident, Severity
from src.web.decisions import load_decision_record, record_human_decision
from src.web.server import create_server


def test_human_decision_audit_log_preserves_pending_and_not_applied(tmp_path):
    pkg = ApprovalPackage(
        incident=Incident(
            incident_id="DEC-1",
            signal_summary="test",
            failure_domain="data_pipeline",
            severity=Severity(level="high", justification="test"),
            first_affected_component="svc",
        )
    )
    (tmp_path / "package.json").write_text(pkg.model_dump_json(indent=2), encoding="utf-8")

    # Reject missing reason
    with pytest.raises(ValueError):
        record_human_decision(tmp_path, "approve", reviewer="sre", reason="")

    # Reject request_more_investigation without details
    with pytest.raises(ValueError):
        record_human_decision(tmp_path, "request_more_investigation", reviewer="sre", reason="need logs", additional_investigation_details="")

    r1 = record_human_decision(
        tmp_path,
        "request_more_investigation",
        reviewer="Alice SRE",
        reason="Need upstream DDL diff",
        additional_investigation_details="Check warehouse schema history",
    )
    assert r1["package_status"] == "pending_human_decision"
    assert r1["applied_status"] == "NOT APPLIED"
    assert len(r1["audit_history"]) == 1
    assert r1["latest_decision"]["decision"] == "request_more_investigation"

    r2 = record_human_decision(
        tmp_path,
        "approve",
        reviewer="Bob Lead",
        reason="Verified DDL diff and rollback plan",
    )
    assert len(r2["audit_history"]) == 2
    assert r2["latest_decision"]["decision"] == "approve"
    assert r2["package_status"] == "pending_human_decision"
    assert r2["applied_status"] == "NOT APPLIED"

    # Package JSON on disk was never mutated
    reloaded = ApprovalPackage.model_validate_json((tmp_path / "package.json").read_text(encoding="utf-8"))
    assert reloaded.status == "pending_human_decision"


def test_human_decision_api_endpoint_on_real_server(tmp_path, monkeypatch):
    # Point a temporary investigation directory under verification/_test_dec_tmp
    from pathlib import Path
    from src.web import server

    test_out = Path(server.ROOT) / "output" / "test_human_decision_tmp"
    test_out.mkdir(parents=True, exist_ok=True)
    pkg = ApprovalPackage(
        incident=Incident(
            incident_id="DEC-API-1",
            signal_summary="API 503",
            failure_domain="api_failure_or_rate_limit",
            severity=Severity(level="high", justification="SLA"),
            first_affected_component="billing_api",
        )
    )
    (test_out / "package.json").write_text(pkg.model_dump_json(indent=2), encoding="utf-8")

    srv = create_server("127.0.0.1", 0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{port}"
        inv_id = "output/test_human_decision_tmp"
        req = urllib.request.Request(
            f"{base}/api/investigations/{inv_id}/decision",
            data=json.dumps({"decision": "reject", "reviewer": "SRE", "reason": "Insufficient rollback detail"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            assert r.status == 200
            res = json.loads(r.read().decode("utf-8"))
            assert res["latest_decision"]["decision"] == "reject"
            assert res["applied_status"] == "NOT APPLIED"

        with urllib.request.urlopen(f"{base}/api/investigations/{inv_id}/decision", timeout=10) as r:
            res2 = json.loads(r.read().decode("utf-8"))
            assert len(res2["audit_history"]) >= 1
    finally:
        srv.shutdown()
        srv.server_close()
        import shutil
        shutil.rmtree(test_out, ignore_errors=True)
