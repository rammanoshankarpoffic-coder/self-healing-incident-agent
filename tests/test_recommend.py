from src.agent import recommend as rec


def test_target_must_be_in_evidence():
    ev = {"E1": {"excerpt": "cron: 30 3 * * * in schedules.yaml"}}
    assert rec._grounded("config/schedules.yaml", ev)
    assert not rec._grounded("terraform/main.tf", ev)


def test_recommendation_is_never_applied(monkeypatch):
    result = {
        "root_cause": {"underlying_cause": "x", "symptom": "y", "causal_chain": [], "confidence": 0.8},
        "evidence": {"E1": {"tool": "get_changes", "source_ref": "s", "excerpt": "schedules.yaml changed"}},
        "incident": {"first_affected_component": "c"},
    }
    monkeypatch.setattr(rec, "generate", lambda *a, **k: (
        '{"action_type": "configuration_change", "target": "schedules.yaml", '
        '"proposed_change": "restore cron", "risks": ["a", "b"], "impacted_components": [], '
        '"validation_approach": "rerun", "rollback": "revert", "containment": "none"}'))
    out = rec.recommend(result)
    assert out["applied_status"] == "NOT APPLIED"
    assert out["proposed_change"].startswith("PROPOSED")
    assert out["rollback"] and out["validation_approach"]