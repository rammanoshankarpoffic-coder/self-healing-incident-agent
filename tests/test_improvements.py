import json
from pathlib import Path

from src.agent import assemble as asm
from src.agent import orchestrator as orch
from src.agent import llm
from src.outputs import render
from src.schemas.models import ApprovalPackage


def test_hypothesis_evidence_and_timeline_components_survive_assemble(tmp_path):
    result = {
        "incident": {
            "symptom": "Dashboard stale",
            "is_real_incident": True,
            "failure_domain": "schema_or_contract_change",
            "severity": "P1",
            "severity_justification": "SLA breach",
            "sla_breached": True,
            "related_alert_ids": ["ALT-101", "ALT-102"],
            "first_affected_component": "reconcile_ledger",
            "blast_radius": ["billing_api", "executive_revenue_dashboard"],
        },
        "hypotheses": [
            {
                "id": "H1",
                "statement": "Schema change broke SQL query",
                "status": "confirmed",
                "reason": "E1 and E2 show column rename and SQL error",
                "supporting_evidence_ids": ["E1", "E2"],
                "refuting_evidence_ids": [],
            },
            {
                "id": "H2",
                "statement": "Auth service outage",
                "status": "rejected",
                "reason": "E3 shows auth-service healthcheck passed",
                "supporting_evidence_ids": [],
                "refuting_evidence_ids": ["E3"],
            },
        ],
        "timeline": [
            {
                "time": "2026-12-29T09:14:18Z",
                "component": "payments_raw",
                "event": "schema sync drift",
                "evidence_ids": ["E1"],
            },
            {
                "time": "2026-12-29T09:15:02Z",
                "component": "reconcile_ledger",
                "event": "unknown column user_account_id",
                "evidence_ids": ["E2"],
            },
        ],
        "root_cause": {
            "symptom": "Dashboard stale",
            "immediate_failure": "SQL execution failed",
            "underlying_cause": "Column user_account_id renamed to account_uid",
            "earliest_causal_change": "schema sync at 09:14:18Z",
            "where": "models/reconcile_ledger.sql",
            "causal_chain": [
                {"step": "Column renamed", "evidence_ids": ["E1"], "quote": "renamed"},
            ],
            "five_whys": [
                {"why": "Why did SQL fail?", "answer": "Column renamed", "evidence_ids": ["E1"]},
            ],
            "confidence": 0.75,
            "confidence_rationale": "Verified across 2 sources.",
            "missing_evidence": ["Live DB DDL"],
        },
        "evidence_correlations": [
            {"sources": ["E1", "E2"], "relationship": "rename -> SQL error", "causal_significance": "direct cause"}
        ],
        "detection_gaps": [
            {"gap": "No schema contract check", "category": "schema_compatibility", "confirmed_or_inferred": "inferred", "evidence_ids": ["E1"], "recommendation": "Add dbt contract test"}
        ],
        "red_herrings": [
            {"event": "auth-service healthcheck", "evidence_id": "E3", "why_unrelated": "0 errors"}
        ],
        "contributing_factors": ["Non-fatal drift notice ignored"],
    }

    pkg, warnings = asm.assemble(result, "TEST-INC", str(tmp_path))
    assert pkg.incident.related_alert_ids == ["ALT-101", "ALT-102"]
    assert pkg.incident.severity.sla_breached is True
    assert "billing_api" in pkg.incident.blast_radius
    assert pkg.hypotheses[0].supporting_evidence_ids == ["E1", "E2"]
    assert pkg.hypotheses[1].refuting_evidence_ids == ["E3"]
    assert pkg.timeline[0].component == "payments_raw"
    assert pkg.timeline[1].component == "reconcile_ledger"

    md = (tmp_path / "report.md").read_text(encoding="utf-8")
    html = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert "## 1. Executive Summary" in md
    assert "## 20. Security and Prompt-Injection Findings" in md
    assert "E1, E2" in md
    assert "payments_raw" in md and "payments_raw" in html
    assert "reconcile_ledger" in md and "reconcile_ledger" in html
    assert "No schema contract check" in md and "No schema contract check" in html


def test_enforce_honesty_clears_resolved_overconfident_warning():
    rc = {
        "symptom": "s",
        "underlying_cause": "c",
        "causal_chain": [{"step": "a", "evidence_ids": ["E1"], "quote": "q", "verified": True}],
        "confidence": 0.95,
        "missing_evidence": ["deploy logs"],
    }
    problems = ["OVERCONFIDENT: missing_evidence is listed, so confidence must be <= 0.8 (got 0.95)"]
    out = orch.enforce_honesty(rc, problems)
    assert out["confidence"] == 0.8
    assert out["grounding_problems"] == []
    assert "0.95 to 0.80" in out["confidence_rationale"]


def test_llm_fallback_rotates_on_first_failure(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "bad-model")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "good-model,bad-model")
    monkeypatch.setattr(llm.time, "sleep", lambda *_: None)

    calls = []

    def fake_gemini(model, seed, system, prompt, json_mode):
        calls.append(model)
        if model == "bad-model":
            raise RuntimeError("404 NOT_FOUND")
        return '{"ok": true}', 10, 5

    monkeypatch.setattr(llm, "_call_gemini", fake_gemini)
    out = llm.generate("hello", use_cache=False, retries=3)
    assert out == '{"ok": true}'
    assert calls == ["bad-model", "good-model"]
