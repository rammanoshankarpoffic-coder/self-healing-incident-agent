import json
import threading
import urllib.error
import urllib.request

from src.agent import llm, orchestrator as orch
from src.agent.verify import verify_diagnosis
from src.outputs import render
from src.safety.validator import validate_outputs
from src.schemas.models import (
    ApprovalPackage,
    Claim,
    Evidence,
    Hypothesis,
    Incident,
    RootCause,
    Severity,
    TimelineEvent,
)
from src.web.server import create_server


def test_tool_arg_prevalidation_blocks_malformed_calls():
    state = orch.State("bundle", "sig")
    state.tool_names = {"read_file"}
    state.tool_spec_map = {
        "read_file": {
            "name": "read_file",
            "args_schema": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "max_lines": {"type": "integer"}},
                "required": ["path"],
            },
        }
    }
    assert orch.run_tool(state, "read_file", {}, "missing path") is None
    assert orch.run_tool(state, "read_file", {"path": "x", "max_lines": "bad"}, "bad type") is None
    assert state.tool_calls == 0
    assert len(state.evidence) == 0
    assert len(state.tool_metrics) == 2
    assert all(not m["success"] for m in state.tool_metrics)


def test_independent_verification_detects_weak_and_strong_diagnoses():
    ev = {
        "E1": {"source_ref": "changes/changes.json#2", "tool": "get_changes", "excerpt": "renamed user_account_id"},
        "E2": {"source_ref": "logs/reconcile_ledger.log:1", "tool": "search_logs", "excerpt": "unknown column user_account_id"},
    }
    hyps = [{"id": "H1", "status": "confirmed", "statement": "schema rename", "supporting_evidence_ids": ["E1"], "refuting_evidence_ids": []}]
    tl = [
        {"time": "2026-12-29T09:14:18Z", "component": "payments_raw"},
        {"time": "2026-12-29T09:15:02Z", "component": "reconcile_ledger"},
    ]
    good_rc = {
        "symptom": "Dashboard stale",
        "underlying_cause": "Column renamed in payments_raw",
        "where": "reconcile_ledger",
        "causal_chain": [
            {"step": "renamed", "evidence_ids": ["E1"], "verified": True},
            {"step": "sql failed", "evidence_ids": ["E2"], "verified": True},
        ],
        "missing_evidence": ["deploy history"],
    }
    v_good = verify_diagnosis(good_rc, tl, hyps, ev)
    assert v_good["status"] == "verified_with_caveats"

    bad_rc = {
        "symptom": "Dashboard stale",
        "underlying_cause": "Dashboard stale",
        "where": "dashboard",
        "causal_chain": [{"step": "unverified", "evidence_ids": ["E1"], "verified": False}],
        "missing_evidence": [],
    }
    v_bad = verify_diagnosis(bad_rc, tl, hyps, ev)
    assert v_bad["status"] == "failed"
    assert v_bad["confidence_adjustment"] < 0


def test_validator_checks_package_and_reports(tmp_path):
    pkg = ApprovalPackage(
        incident=Incident(
            incident_id="INC-VAL-1",
            signal_summary="API 503",
            failure_domain="data_pipeline",
            severity=Severity(level="high", justification="SLA at risk"),
            first_affected_component="reconcile_ledger",
        ),
        timeline=[TimelineEvent(timestamp="2026-12-29T09:15:02Z", component="reconcile_ledger", description="failed", evidence_ids=["E1"])],
        hypotheses=[Hypothesis(hypothesis_id="H1", statement="schema drift", status="confirmed", supporting_evidence_ids=["E1"], opened_at="t1", closed_at="t2")],
        evidence=[Evidence(evidence_id="E1", tool_call_id="tc-1", tool="search_logs", source_ref="logs/a.log:1", excerpt="unknown column", timestamp="2026-12-29T09:15:02Z")],
        root_cause=RootCause(
            symptom="API 503",
            cause="Column renamed",
            where="reconcile_ledger",
            causal_chain=["Column renamed"],
            claims=[Claim(statement="unknown column", evidence_ids=["E1"], quote="unknown column")],
            confidence=0.6,
            evidence_ids=["E1"],
            missing_evidence=["deploy log"],
        ),
    )
    render(pkg, tmp_path)
    res = validate_outputs(tmp_path)
    assert res["passed"] is True
    assert all(c["passed"] for c in res["checks"])


def test_llm_task_routing(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "base-model")
    monkeypatch.setenv("LLM_REASONING_MODEL", "reason-model")
    monkeypatch.setenv("LLM_STRUCTURED_MODEL", "struct-model")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "")
    seen = []

    def fake(model, seed, system, prompt, json_mode):
        seen.append(model)
        return "{}", 1, 1

    monkeypatch.setattr(llm, "_call_gemini", fake)
    llm.generate("p", use_cache=False, retries=1, task="reasoning")
    llm.generate("p", use_cache=False, retries=1, task="structured")
    assert seen == ["reason-model", "struct-model"]


def test_web_server_endpoints_and_path_traversal():
    srv = create_server("127.0.0.1", 0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{base}/") as r:
            assert r.status == 200
            assert b"IncidentIQ" in r.read()
        with urllib.request.urlopen(f"{base}/api/health") as r:
            h = json.loads(r.read().decode("utf-8"))
            assert h["status"] == "healthy"
            assert "models" in h
        with urllib.request.urlopen(f"{base}/api/bundles") as r:
            b = json.loads(r.read().decode("utf-8"))
            assert isinstance(b["bundles"], list)
        with urllib.request.urlopen(f"{base}/api/investigations") as r:
            inv = json.loads(r.read().decode("utf-8"))
            assert "metrics" in inv and "investigations" in inv

        try:
            urllib.request.urlopen(f"{base}/assets/../../.env")
            assert False, "Expected 403/404 on path traversal"
        except urllib.error.HTTPError as e:
            assert e.code in (403, 404)
    finally:
        srv.shutdown()
        srv.server_close()
