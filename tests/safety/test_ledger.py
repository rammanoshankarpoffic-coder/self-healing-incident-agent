import pytest

from src.safety.ledger import EvidenceLedger
from src.schemas.models import (ApprovalPackage, Claim, Hypothesis, Incident,
                                RootCause, Severity, ToolResult)

LOG = ("2026-12-19 02:00:01 INFO  ingest started\n"
       "2026-12-19 02:00:09 ERROR column 'order_total' not found in source file\n"
       "2026-12-19 02:00:10 WARN  load skipped")


def tr(call_id="t1", content=LOG, ref="logs/ingest.log"):
    return ToolResult(tool_call_id=call_id, tool="read_log", args={}, content=content,
                      source_ref=ref, timestamp="2026-12-19T02:05:00Z")


def rc(**kw):
    base = dict(symptom="dashboard stale", cause="upstream column renamed", where="ingest job",
                confidence=0.5, missing_evidence=["deploy history"])
    base.update(kw)
    return RootCause(**base)


def test_add_stores_exact_excerpt_and_returns_id():
    led = EvidenceLedger()
    eid = led.add(tr(), "ERROR column 'order_total' not found in source file")
    assert eid == "E1"
    assert led.get(eid).excerpt == "ERROR column 'order_total' not found in source file"
    assert led.add(tr(), "ERROR column 'order_total' not found in source file") == "E1"   # no duplicate
    assert len(led) == 1


def test_add_rejects_excerpt_not_in_output():
    with pytest.raises(ValueError):
        EvidenceLedger().add(tr(), "FATAL disk is full on node-7")


def test_valid_claim_passes():
    led = EvidenceLedger()
    e1 = led.add(tr(), "ERROR column 'order_total' not found in source file")
    e2 = led.add(tr("t2", "commit 9f1 renamed order_total to total_amount", "git:9f1"),
                 "renamed order_total to total_amount")
    r = rc(evidence_ids=[e1, e2], confidence=0.85, missing_evidence=[],
           claims=[Claim(statement="column missing", evidence_ids=[e1],
                         quote="column 'order_total' not found")])
    assert led.validate(r) == []


def test_fabricated_quote_is_rejected():
    led = EvidenceLedger()
    e1 = led.add(tr(), "ERROR column 'order_total' not found in source file")
    r = rc(evidence_ids=[e1],
           claims=[Claim(statement="disk full", evidence_ids=[e1], quote="ERROR disk is full on node-7")])
    problems = led.validate(r)
    assert any(p.startswith("QUOTE_NOT_FOUND") for p in problems)


def test_unknown_evidence_id_is_rejected():
    led = EvidenceLedger()
    r = rc(evidence_ids=["E99"], claims=[Claim(statement="x", evidence_ids=["E42"])])
    problems = led.validate(r)
    assert sum(p.startswith("UNKNOWN_EVIDENCE") for p in problems) == 2


def test_claim_without_evidence_is_rejected():
    r = rc(claims=[Claim(statement="trust me")])
    assert any(p.startswith("UNSUPPORTED_CLAIM") for p in EvidenceLedger().validate(r))


def test_quote_with_ellipsis_and_whitespace_differences():
    led = EvidenceLedger()
    e1 = led.add(tr(), "ERROR column 'order_total' not found in source file")
    ok = rc(evidence_ids=[e1], claims=[Claim(statement="s", evidence_ids=[e1],
                                             quote="ingest started ... column  'order_total' not found")])
    assert led.validate(ok) == []
    wrong_order = rc(evidence_ids=[e1], claims=[Claim(statement="s", evidence_ids=[e1],
                                                      quote="load skipped ... ingest started")])
    assert any(p.startswith("QUOTE_NOT_FOUND") for p in led.validate(wrong_order))


def test_overconfident_with_no_evidence_is_rejected():
    r = rc(confidence=0.9, missing_evidence=[])
    problems = EvidenceLedger().validate(r)
    assert any(p.startswith("OVERCONFIDENT") for p in problems)
    assert any(p.startswith("MISSING_EVIDENCE_REQUIRED") for p in problems)


def test_single_source_cannot_be_highly_confident():
    led = EvidenceLedger()
    e1 = led.add(tr(), "ERROR column 'order_total' not found in source file")
    assert any(p.startswith("OVERCONFIDENT") for p in led.validate(rc(evidence_ids=[e1], confidence=0.8, missing_evidence=[])))
    assert led.validate(rc(evidence_ids=[e1], confidence=0.55, missing_evidence=[])) == []


def test_low_confidence_must_list_missing_evidence():
    led = EvidenceLedger()
    e1 = led.add(tr(), "ERROR column 'order_total' not found in source file")
    assert any(p.startswith("MISSING_EVIDENCE_REQUIRED") for p in led.validate(rc(evidence_ids=[e1], confidence=0.3, missing_evidence=[])))
    assert led.validate(rc(evidence_ids=[e1], confidence=0.3, missing_evidence=["no deploy history"])) == []


def test_listing_gaps_caps_confidence():
    led = EvidenceLedger()
    e1 = led.add(tr(), "ERROR column 'order_total' not found in source file")
    e2 = led.add(tr("t2", "renamed order_total", "git:9f1"), "renamed order_total")
    assert any(p.startswith("OVERCONFIDENT") for p in led.validate(rc(evidence_ids=[e1, e2], confidence=0.95, missing_evidence=["x"])))


def test_symptom_must_differ_from_cause():
    led = EvidenceLedger()
    e1 = led.add(tr(), "ERROR column 'order_total' not found in source file")
    r = rc(symptom="Column renamed", cause="column  renamed", evidence_ids=[e1])
    assert any(p.startswith("SYMPTOM_EQUALS_CAUSE") for p in led.validate(r))


def test_validate_package_checks_hypotheses_and_timeline():
    led = EvidenceLedger()
    inc = Incident(incident_id="i", signal_summary="s", failure_domain="other_unclassified",
                   severity=Severity(level="low", justification="j"), first_affected_component="c")
    pkg = ApprovalPackage(incident=inc, hypotheses=[
        Hypothesis(hypothesis_id="H1", statement="x", opened_at="t", supporting_evidence_ids=["E7"])])
    assert any(p.startswith("UNKNOWN_EVIDENCE") for p in led.validate_package(pkg))
