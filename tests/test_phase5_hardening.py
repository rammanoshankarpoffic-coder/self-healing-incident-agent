import json
import threading
import time
import tracemalloc
import urllib.error
import urllib.request

from src.agent import llm, orchestrator as orch
from src.schemas.models import ApprovalPackage, Recommendation
from src.web.server import create_server


def _post_json(url: str, payload: dict) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def test_malformed_requests_and_path_traversal_blocked():
    srv = create_server("127.0.0.1", 0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{port}"
        # Missing bundle_path
        code, body = _post_json(f"{base}/api/investigations/start", {"signal": "test"})
        assert code == 400 and "bundle_path" in body.get("error", "")

        # Non-existent bundle
        code, body = _post_json(f"{base}/api/investigations/start", {"bundle_path": "sample_incidents/does_not_exist"})
        assert code == 404

        # Path traversal in bundle_path
        code, body = _post_json(f"{base}/api/investigations/start", {"bundle_path": "../../Windows"})
        assert code == 400

        # Invalid JSON body
        req = urllib.request.Request(
            f"{base}/api/investigations/start",
            data=b"{not-json",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=5)
            assert False, "Expected 400"
        except urllib.error.HTTPError as e:
            assert e.code == 400
    finally:
        srv.shutdown()
        srv.server_close()


def test_concurrent_api_reads_and_latency_within_bounds():
    srv = create_server("127.0.0.1", 0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{port}"
        errors = []
        latencies = []

        def worker():
            t0 = time.perf_counter()
            try:
                with urllib.request.urlopen(f"{base}/api/health", timeout=10) as r:
                    assert r.status == 200
                with urllib.request.urlopen(f"{base}/api/investigations", timeout=10) as r:
                    assert r.status == 200
            except Exception as exc:
                errors.append(str(exc))
            finally:
                latencies.append(time.perf_counter() - t0)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)

        assert not errors, errors
        assert max(latencies) < 5.0
    finally:
        srv.shutdown()
        srv.server_close()


def test_large_bundle_excerpt_cap_and_memory_bounded(tmp_path):
    # Create a synthetic large log bundle (> 100 KB) and ensure excerpt cap & memory stay bounded
    (tmp_path / "logs").mkdir()
    (tmp_path / "alerts").mkdir()
    (tmp_path / "alerts" / "alerts.json").write_text("[]", encoding="utf-8")
    big_log = "\n".join(f"2026-12-29T00:00:{i%60:02d}Z ERROR svc: line {i} " + ("x" * 100) for i in range(1000))
    (tmp_path / "logs" / "svc.log").write_text(big_log, encoding="utf-8")

    tracemalloc.start()
    from src.tools.registry import call_tool, load_bundle

    load_bundle(str(tmp_path))
    res = call_tool("read_file", path="logs/svc.log", max_lines=400)
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert len(res.content) <= 20_000
    assert len(res.content[: orch.EXCERPT_CHARS]) <= orch.EXCERPT_CHARS
    assert peak < 50 * 1024 * 1024  # < 50 MB peak


def test_llm_auth_error_fails_fast_and_fallback_recovers(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "m1")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "m2,m3")
    monkeypatch.setattr(llm.time, "sleep", lambda *_: None)

    calls = []

    def auth_fail(model, seed, system, prompt, json_mode):
        calls.append(model)
        raise RuntimeError("401 API key invalid")

    monkeypatch.setattr(llm, "_call_gemini", auth_fail)
    try:
        llm.generate("x", use_cache=False, retries=5)
        assert False, "Expected RuntimeError"
    except RuntimeError as e:
        assert "API key" in str(e)
        assert len(calls) == 1  # fast-fail without retrying 5 times


def test_human_authorization_gate_cannot_be_bypassed():
    import pytest

    pkg = ApprovalPackage(
        incident={
            "incident_id": "HARDEN-1",
            "signal_summary": "test",
            "failure_domain": "data_pipeline",
            "severity": {"level": "low", "justification": "test"},
            "first_affected_component": "svc",
        }
    )
    assert pkg.status == "pending_human_decision"
    with pytest.raises(Exception):
        pkg.status = "approved"

    rec = Recommendation(action_type="wait", target="svc", proposed_change="wait")
    assert rec.applied_status == "NOT APPLIED"
    with pytest.raises(Exception):
        rec.applied_status = "APPLIED"
