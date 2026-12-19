"""Shared data contract for the read-only incident-investigation agent.

Owner: Person C. Do not change field names without telling the team.
Hard invariants enforced here:
  * ApprovalPackage.status is ALWAYS "pending_human_decision".
  * Recommendation.applied_status is ALWAYS "NOT APPLIED".
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    # extra="forbid" catches contract drift early (typos, undeclared fields).
    # validate_assignment=True means pkg.status = "approved" raises an error.
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


# ---------------------------------------------------------------- tools / evidence

class ToolResult(_Base):
    """Returned by src/tools/registry.py call_tool(). content is ALREADY sanitized."""
    tool_call_id: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    content: str
    source_ref: str                      # e.g. "logs/ingest.log:L42" or "git:abc123:src/etl.py"
    timestamp: str                       # ISO-8601
    injection_flags: list[str] = Field(default_factory=list)


class Evidence(_Base):
    """One ledger entry: the exact excerpt retrieved from a tool result."""
    evidence_id: str
    tool_call_id: str
    tool: str
    source_ref: str
    excerpt: str                         # exact text, must occur in the tool output
    timestamp: str
    injection_flags: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- investigation

class Hypothesis(_Base):
    hypothesis_id: str
    statement: str
    status: Literal["open", "confirmed", "rejected"] = "open"
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    refuting_evidence_ids: list[str] = Field(default_factory=list)
    opened_at: str
    closed_at: Optional[str] = None
    rationale: str = ""                  # why it was confirmed / rejected


class TimelineEvent(_Base):
    timestamp: str
    component: str
    description: str
    evidence_ids: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- incident

FailureDomain = Literal[
    "data_pipeline",
    "schema_or_contract_change",
    "sql_or_transformation",
    "gcp_service",
    "auth_permissions_connectivity",
    "infrastructure_or_config_change",
    "api_failure_or_rate_limit",
    "data_quality_or_source_data",
    "framework_or_application_code",
    "other_unclassified",                # generic fallback for unseen classes
]


class Severity(_Base):
    level: Literal["low", "medium", "high", "critical"]
    justification: str                   # business impact, SLA breach, downstream spread
    sla_breached: Optional[bool] = None


class Incident(_Base):
    incident_id: str
    signal_summary: str                  # the abnormal signal as received (sanitized)
    is_real_incident: bool = True        # False = judged a false alarm
    detection_rationale: str = ""
    related_alert_ids: list[str] = Field(default_factory=list)
    failure_domain: FailureDomain
    severity: Severity
    first_affected_component: str
    blast_radius: list[str] = Field(default_factory=list)   # downstream components hit


# ---------------------------------------------------------------- diagnosis

class Claim(_Base):
    """A single statement in the RCA. The ledger checks that every evidence id exists
    and that `quote` (if given) really appears in that evidence's retrieved output."""
    statement: str
    evidence_ids: list[str] = Field(default_factory=list)
    quote: Optional[str] = None


class RootCause(_Base):
    symptom: str                         # what was observed downstream
    cause: str                           # the underlying cause
    where: str                           # component / repo / file / config
    causal_chain: list[str] = Field(default_factory=list)   # cause -> ... -> symptom
    claims: list[Claim] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- recommendation

class Recommendation(_Base):
    action_type: Literal[
        "code_change", "configuration_change", "infrastructure_change",
        "permission_change", "data_correction", "wait", "escalate",
    ]
    target: str                          # repo / file / config / resource
    proposed_change: str                 # description or non-applied patch (diff text)
    applied_status: Literal["NOT APPLIED"] = "NOT APPLIED"
    risks: list[str] = Field(default_factory=list)
    impacted_components: list[str] = Field(default_factory=list)
    validation_approach: str = ""
    rollback: str = ""


# ---------------------------------------------------------------- usage / package

class UsageDeclaration(_Base):
    models: list[dict[str, str]] = Field(default_factory=list)   # [{"name":..,"version":..}]
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: int = 0
    wall_clock_seconds: float = 0.0
    external_services: list[str] = Field(default_factory=list)
    seed: Optional[int] = None


class ApprovalPackage(_Base):
    status: Literal["pending_human_decision"] = "pending_human_decision"
    incident: Incident
    timeline: list[TimelineEvent] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    root_cause: Optional[RootCause] = None
    recommendation: Optional[Recommendation] = None      # Level 2; None for Level 1
    injection_flags: list[str] = Field(default_factory=list)
    usage: Optional[UsageDeclaration] = None
    human_options: list[str] = Field(
        default_factory=lambda: ["approve", "reject", "request_more_investigation"]
    )                                    # display-only; agent never acts on these
    created_at: str = ""
