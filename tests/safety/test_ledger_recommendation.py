"""Level 2: ledger checks on the recommendation (target seen in retrieved evidence, NOT APPLIED)."""
import json
from pathlib import Path

from src.safety import ledger as ledger_module
from src.safety.ledger import EvidenceLedger
from src.schemas.models import ApprovalPackage, Incident, Recommendation, Severity, ToolResult

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sample_recommendation.json"
CONTENT = ("get_config: 1 file(s) whose file name matches 'schedules'\n"
           "--- config/schedules.yaml (6 lines)\n"
           "   1| jobs:\n   2|   extract_orders:\n   3|     cron: \"30 3 * * *\"\n   4|     owner: data-platform\n")


def _rec(**over) -> Recommendation:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data.update(over)
    return Recommendation(**data)


def _ledger() -> EvidenceLedger:
    led = EvidenceLedger()
    tr = ToolResult(tool_call_id="tc-1", tool="get_config", args={}, content=CONTENT,
                    source_ref="config/schedules.yaml:1-4", timestamp="2026-12-22T09:00:00Z")
    led.add(tr, 'cron: "30 3 * * *"')
    return led


def _codes(problems):
    return [p.split(":", 1)[0] for p in problems]


def test_fixture_recommendation_passes():
    assert _ledger().validate_recommendation(_rec()) == []


def test_target_not_in_retrieved_evidence_is_flagged_not_raised():
    problems = _ledger().validate_recommendation(_rec(target="payments_export.yaml: amount_minor"))
    assert _codes(problems) == ["RECOMMENDATION_TARGET_NOT_IN_EVIDENCE"]


def test_target_matches_by_file_name_or_dotted_setting():
    led = _ledger()
    assert led.validate_recommendation(_rec(target="services/scheduler/schedules.yaml")) == []
    assert led.validate_recommendation(_rec(target="jobs.extract_orders.cron")) == []
    assert led.validate_recommendation(_rec(target="extract_orders")) == []


def test_not_applied_label_is_enforced_on_objects_and_dicts():
    bad = Recommendation.model_construct(**{**_rec().model_dump(), "applied_status": "APPLIED"})
    assert "RECOMMENDATION_NOT_MARKED_NOT_APPLIED" in _codes(_ledger().validate_recommendation(bad))
    as_dict = {**_rec().model_dump(), "applied_status": "applied"}
    assert "RECOMMENDATION_NOT_MARKED_NOT_APPLIED" in _codes(_ledger().validate_recommendation(as_dict))


def test_wait_and_escalate_need_no_target_in_evidence():
    led = _ledger()
    assert led.validate_recommendation(_rec(action_type="wait", target="no change needed")) == []
    assert led.validate_recommendation(_rec(action_type="escalate", target="on-call data platform")) == []


def test_vague_or_missing_target_is_flagged():
    led = _ledger()
    assert _codes(led.validate_recommendation(_rec(target="the config"))) == ["RECOMMENDATION_TARGET_VAGUE"]
    assert _codes(led.validate_recommendation(_rec(target="   "))) == ["RECOMMENDATION_TARGET_MISSING"]


def test_no_recommendation_means_no_problems():
    assert _ledger().validate_recommendation(None) == []
    assert ledger_module.validate_recommendation(None) == []


def _package(led, rec):
    return ApprovalPackage(
        incident=Incident(incident_id="INC-T", signal_summary="s", failure_domain="data_pipeline",
                          severity=Severity(level="high", justification="j"), first_affected_component="c"),
        evidence=led.export(), recommendation=rec)


def test_validate_package_includes_the_recommendation_checks():
    led = _ledger()
    assert led.validate_package(_package(led, _rec())) == []
    problems = led.validate_package(_package(led, _rec(target="payments_export.yaml")))
    assert _codes(problems) == ["RECOMMENDATION_TARGET_NOT_IN_EVIDENCE"]
    assert led.validate_package(_package(led, None)) == []          # Level 1 packages are unaffected