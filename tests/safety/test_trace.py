import pytest
import json

from src.safety.trace import Tracer, read_trace, start, log

SECRET = "AKIA" + "IOSFODNN7EXAMPLE"
PASSWORD = "S3cr3t" + "Pass99"
EMAIL = "ravi.kumar" + "@example.com"


def test_log_appends_jsonl_lines_with_sequence(tmp_path):
    t = Tracer("INC-1", tmp_path / "trace.jsonl")
    t.log({"type": "tool_call", "tool": "read_log"})
    t.log({"type": "hypothesis_opened", "id": "H1"})
    lines = (tmp_path / "trace.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    first, second = (json.loads(x) for x in lines)
    assert (first["seq"], second["seq"]) == (1, 2)
    assert first["incident_id"] == "INC-1" and "ts" in first
    assert second["type"] == "hypothesis_opened"


def test_secrets_never_reach_the_trace_file(tmp_path):
    t = Tracer("INC-2", tmp_path / "trace.jsonl")
    t.log({"type": "tool_result", "args": {"password": PASSWORD, "note": "key " + SECRET},
           "content": "mail " + EMAIL})
    text = (tmp_path / "trace.jsonl").read_text(encoding="utf-8")
    for s in (SECRET, PASSWORD, EMAIL):
        assert s not in text


def test_numbering_continues_when_file_exists(tmp_path):
    p = tmp_path / "trace.jsonl"
    Tracer("INC-3", p).log({"type": "a"})
    again = Tracer("INC-3", p).log({"type": "b"})
    assert again["seq"] == 2
    assert [e["type"] for e in read_trace(p)] == ["a", "b"]


def test_module_level_start_and_log(tmp_path):
    start("INC 4/odd name", out_dir=tmp_path)
    log({"type": "incident_received"})
    files = list(tmp_path.rglob("trace.jsonl"))
    assert len(files) == 1 and "INC_4_odd_name" in str(files[0])
    assert read_trace(files[0])[0]["type"] == "incident_received"


def test_start_connects_the_tool_guard_to_the_trace(tmp_path, monkeypatch):
    guard = pytest.importorskip("src.tools.guard")
    from src.safety import trace as trace_mod
    captured = []
    monkeypatch.setattr(guard, "set_trace_hook", captured.append)
    trace_mod.start("INC-HOOK", out_dir=tmp_path)
    assert len(captured) == 1
    captured[0]({"event": "guard_violation", "kind": "blocked_file", "target": "expected_answer.json"})
    events = trace_mod.read_trace(next(tmp_path.rglob("trace.jsonl")))
    assert events[-1]["type"] == "guard_violation" and events[-1]["target"] == "expected_answer.json"
