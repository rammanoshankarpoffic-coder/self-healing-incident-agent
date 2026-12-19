import pytest
from pydantic import ValidationError
from src.schemas.models import (ApprovalPackage, Incident, Severity,
                                Recommendation, RootCause)


def _incident():
    return Incident(incident_id="i1", signal_summary="x", failure_domain="other_unclassified",
                    severity=Severity(level="low", justification="test"),
                    first_affected_component="c")


def test_status_is_always_pending():
    pkg = ApprovalPackage(incident=_incident())
    assert pkg.status == "pending_human_decision"
    with pytest.raises(ValidationError):
        pkg.status = "approved"
    with pytest.raises(ValidationError):
        ApprovalPackage(incident=_incident(), status="applied")


def test_recommendation_always_not_applied():
    with pytest.raises(ValidationError):
        Recommendation(action_type="wait", target="t", proposed_change="p", applied_status="APPLIED")


def test_confidence_range():
    with pytest.raises(ValidationError):
        RootCause(symptom="s", cause="c", where="w", confidence=1.5)
