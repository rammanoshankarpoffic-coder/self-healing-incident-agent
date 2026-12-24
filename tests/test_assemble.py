
from src.agent.assemble import assemble


def test_detection_rationale_does_not_repeat_unverified_cause(tmp_path):
    result = {
        "incident": {
            "symptom": "reconciliation mismatch and row count anomaly",
            "reasoning": (
                "A late customer file caused the row count anomaly."
            ),
            "is_real_incident": True,
            "failure_domain": "data_pipeline",
            "severity": "high",
            "severity_justification": "Financial reporting mismatch",
            "first_affected_component": "mart_daily_sales",
        },
        "root_cause": None,
    }

    package, _ = assemble(
        result,
        "test_incident",
        str(tmp_path),
    )

    assert "reconciliation mismatch" in package.incident.detection_rationale
    assert "does not assert root cause" in package.incident.detection_rationale
    assert "late customer file caused" not in package.incident.detection_rationale
