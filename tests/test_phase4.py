from src.agent import orchestrator as orch
from src.agent.verify import verify_diagnosis


def test_repeated_invalid_calls_are_suppressed_and_fed_back(monkeypatch):
    monkeypatch.setattr(orch.deps, "trace_log", lambda *a, **k: None)
    state = orch.State("bundle", "sig")
    state.tool_names = {"read_file"}
    state.tool_spec_map = {
        "read_file": {
            "name": "read_file",
            "args_schema": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        }
    }
    assert orch.run_tool(state, "read_file", {}, "first invalid") is None
    assert orch.run_tool(state, "read_file", {}, "duplicate invalid") is None
    # Second identical invalid call is suppressed before logging another error
    assert len(state.validation_errors) == 1
    assert state.validation_errors[0]["tool"] == "read_file"


def test_parse_discovered_files_and_auto_inspect(monkeypatch):
    monkeypatch.setattr(orch.deps, "trace_log", lambda *a, **k: None)
    state = orch.State("bundle", "sig")
    state.tool_names = {"read_file"}
    state.tool_spec_map = {
        "read_file": {
            "name": "read_file",
            "args_schema": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        }
    }
    sample_dir = (
        "read_file: directory . - 4 file(s)\n"
        "  metrics/metrics.json (105 bytes)\n"
        "  meta/meta.json (814 bytes)\n"
        "  config/schema.json (260 bytes)\n"
        "  logs/logs.json (877 bytes)\n"
    )
    files = orch._parse_discovered_files(sample_dir)
    assert files == ["metrics/metrics.json", "meta/meta.json", "config/schema.json", "logs/logs.json"]
    state.discovered_files = files

    called = []

    class FakeRes:
        def __init__(self, path):
            self.tool = "read_file"
            self.source_ref = path
            self.content = f"content of {path}"
            self.timestamp = "2026-12-29T00:00:00Z"
            self.injection_flags = []

    monkeypatch.setattr(orch.deps, "call_tool", lambda name, **kw: called.append(kw["path"]) or FakeRes(kw["path"]))
    monkeypatch.setattr(orch.deps, "ledger_add", lambda res, exc: f"E{len(called)}")

    orch._auto_inspect_priority_files(state)
    assert "metrics/metrics.json" in called
    assert "meta/meta.json" in called
    assert "config/schema.json" in called
    assert "logs/logs.json" not in called


def test_verify_diagnosis_checks_evidence_coverage():
    ev = {"E1": {"source_ref": "a.json", "tool": "read_file", "excerpt": "x"}}
    hyps = [{"id": "H1", "status": "confirmed", "supporting_evidence_ids": ["E1"], "refuting_evidence_ids": []}]
    rc = {
        "symptom": "down",
        "underlying_cause": "bad config",
        "where": "svc",
        "causal_chain": [{"step": "s1", "evidence_ids": ["E1"], "verified": True}],
        "missing_evidence": ["logs"],
    }
    cov = {"discovered_files": ["a", "b", "c", "d", "e"], "inspected_files": ["a"], "coverage_ratio": 0.2}
    res = verify_diagnosis(rc, [{"time": "2026-12-29T00:00:00Z", "component": "svc"}], hyps, ev, evidence_coverage=cov)
    cov_check = [c for c in res["checks"] if c["name"] == "evidence_coverage_adequate"][0]
    assert cov_check["passed"] is False
    assert res["confidence_adjustment"] < 0
