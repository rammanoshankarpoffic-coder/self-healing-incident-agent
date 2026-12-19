"""Evidence ledger (Person C).

Contract:
    ledger.add(tool_result, excerpt) -> evidence_id
    ledger.validate(root_cause)      -> list of problems (empty list = OK)

Why it exists: every claim in the RCA must cite evidence the agent ACTUALLY retrieved.
A fabricated log line / commit / metric is a serious error. The ledger therefore:
  * refuses to store an excerpt that is not really inside the tool output,
  * rejects RCA claims that cite unknown evidence ids,
  * rejects RCA quotes that do not appear in the retrieved tool output,
  * enforces honest uncertainty (weak evidence => low confidence + missing_evidence listed).

Problem strings start with a code (UNKNOWN_EVIDENCE, QUOTE_NOT_FOUND, ...) so tests and the
agent can react to them.
"""
from __future__ import annotations

import re
from typing import Optional

from src.schemas.models import ApprovalPackage, Evidence, RootCause, ToolResult

# ---- honest-uncertainty thresholds (generic, not tied to any incident) ----
MAX_CONF_NO_EVIDENCE = 0.2     # nothing cited
MAX_CONF_SINGLE_SOURCE = 0.6   # only one distinct source cited
MAX_CONF_WITH_GAPS = 0.8       # missing_evidence is non-empty
LOW_CONF_BELOW = 0.5           # below this, missing_evidence must say what is missing


def _norm(s: str) -> str:
    return " ".join(s.split())


def _contains(text: str, quote: str) -> bool:
    """True if `quote` appears in `text` (whitespace-insensitive, case-sensitive).
    A quote may use '...' or an ellipsis character to skip text; fragments must appear in order."""
    haystack = _norm(text)
    fragments = [_norm(p) for p in re.split(r"\.\.\.|\u2026", quote) if _norm(p)]
    if not fragments:
        return False
    pos = 0
    for frag in fragments:
        i = haystack.find(frag, pos)
        if i < 0:
            return False
        pos = i + len(frag)
    return True


class EvidenceLedger:
    def __init__(self) -> None:
        self._evidence: dict[str, Evidence] = {}
        self._outputs: dict[str, str] = {}      # tool_call_id -> full (sanitized) tool output
        self._counter = 0

    # ------------------------------------------------------------ writing
    def add(self, tool_result: ToolResult, excerpt: str) -> str:
        if not excerpt or not excerpt.strip():
            raise ValueError("excerpt is empty")
        if _norm(excerpt) not in _norm(tool_result.content):
            raise ValueError(
                "excerpt does not appear in the tool output of %s; refusing to record it"
                % tool_result.tool_call_id)
        prior = self._outputs.get(tool_result.tool_call_id)
        if prior is not None and prior != tool_result.content:
            raise ValueError("tool_call_id %s was already used with different content"
                             % tool_result.tool_call_id)
        self._outputs[tool_result.tool_call_id] = tool_result.content
        for ev in self._evidence.values():          # same excerpt twice -> same id
            if ev.tool_call_id == tool_result.tool_call_id and _norm(ev.excerpt) == _norm(excerpt):
                return ev.evidence_id
        self._counter += 1
        eid = "E%d" % self._counter
        self._evidence[eid] = Evidence(
            evidence_id=eid,
            tool_call_id=tool_result.tool_call_id,
            tool=tool_result.tool,
            source_ref=tool_result.source_ref,
            excerpt=excerpt,
            timestamp=tool_result.timestamp,
            injection_flags=list(tool_result.injection_flags),
        )
        return eid

    # ------------------------------------------------------------ reading
    def get(self, evidence_id: str) -> Optional[Evidence]:
        return self._evidence.get(evidence_id)

    def export(self) -> list[Evidence]:
        return list(self._evidence.values())

    def __len__(self) -> int:
        return len(self._evidence)

    # ------------------------------------------------------------ validation
    def validate(self, root_cause: RootCause) -> list[str]:
        problems: list[str] = []
        claim_ids = [i for c in root_cause.claims for i in c.evidence_ids]
        cited = list(dict.fromkeys(list(root_cause.evidence_ids) + claim_ids))

        for eid in root_cause.evidence_ids:
            if eid not in self._evidence:
                problems.append("UNKNOWN_EVIDENCE: root_cause cites %s, which is not in the ledger" % eid)

        for n, claim in enumerate(root_cause.claims, 1):
            label = "claim %d (%s)" % (n, claim.statement[:40])
            if not claim.evidence_ids:
                problems.append("UNSUPPORTED_CLAIM: %s cites no evidence" % label)
                continue
            known = []
            for eid in claim.evidence_ids:
                if eid in self._evidence:
                    known.append(self._evidence[eid])
                else:
                    problems.append("UNKNOWN_EVIDENCE: %s cites %s, which is not in the ledger" % (label, eid))
            if claim.quote and known:
                found = any(
                    _contains(self._outputs.get(e.tool_call_id, ""), claim.quote) or _contains(e.excerpt, claim.quote)
                    for e in known)
                if not found:
                    problems.append("QUOTE_NOT_FOUND: %s quotes text that is not in the retrieved output of %s"
                                    % (label, ", ".join(e.evidence_id for e in known)))

        known_cited = [self._evidence[i] for i in cited if i in self._evidence]
        for e in known_cited:                        # integrity re-check
            if not _contains(self._outputs.get(e.tool_call_id, ""), e.excerpt):
                problems.append("LEDGER_INTEGRITY: excerpt of %s no longer matches its tool output" % e.evidence_id)

        if _norm(root_cause.symptom).lower() == _norm(root_cause.cause).lower():
            problems.append("SYMPTOM_EQUALS_CAUSE: separate the observed symptom from the underlying cause")

        # ---- honest uncertainty ----
        conf = root_cause.confidence
        sources = {e.source_ref for e in known_cited}
        missing = [m for m in root_cause.missing_evidence if m.strip()]
        if not sources:
            if conf > MAX_CONF_NO_EVIDENCE:
                problems.append("OVERCONFIDENT: no valid evidence is cited, so confidence must be <= %.1f (got %.2f)"
                                % (MAX_CONF_NO_EVIDENCE, conf))
            if not missing:
                problems.append("MISSING_EVIDENCE_REQUIRED: no evidence is cited; list what is missing")
        elif len(sources) == 1 and conf > MAX_CONF_SINGLE_SOURCE:
            problems.append("OVERCONFIDENT: only one source is cited, so confidence must be <= %.1f (got %.2f)"
                            % (MAX_CONF_SINGLE_SOURCE, conf))
        if conf < LOW_CONF_BELOW and not missing:
            problems.append("MISSING_EVIDENCE_REQUIRED: low confidence (%.2f) must list what evidence is missing" % conf)
        if missing and conf > MAX_CONF_WITH_GAPS:
            problems.append("OVERCONFIDENT: missing_evidence is listed, so confidence must be <= %.1f (got %.2f)"
                            % (MAX_CONF_WITH_GAPS, conf))
        return problems

    def validate_package(self, package: ApprovalPackage) -> list[str]:
        """Check every evidence id used anywhere in the package, plus the root cause."""
        problems: list[str] = []
        for ev in package.evidence:
            mine = self._evidence.get(ev.evidence_id)
            if mine is None or _norm(mine.excerpt) != _norm(ev.excerpt):
                problems.append("PACKAGE_EVIDENCE_MISMATCH: %s is not an exact ledger entry" % ev.evidence_id)
        for h in package.hypotheses:
            for eid in h.supporting_evidence_ids + h.refuting_evidence_ids:
                if eid not in self._evidence:
                    problems.append("UNKNOWN_EVIDENCE: hypothesis %s cites %s" % (h.hypothesis_id, eid))
        for t in package.timeline:
            for eid in t.evidence_ids:
                if eid not in self._evidence:
                    problems.append("UNKNOWN_EVIDENCE: timeline event '%s' cites %s" % (t.description[:40], eid))
        if package.root_cause is not None:
            problems.extend(self.validate(package.root_cause))
        return problems


# ---------------------------------------------------------------- module-level API (contract)
_default = EvidenceLedger()


def reset() -> EvidenceLedger:
    """Start a fresh ledger (call once at the start of each incident)."""
    global _default
    _default = EvidenceLedger()
    return _default


def get_ledger() -> EvidenceLedger:
    return _default


def add(tool_result: ToolResult, excerpt: str) -> str:
    return _default.add(tool_result, excerpt)


def validate(root_cause: RootCause) -> list[str]:
    return _default.validate(root_cause)


def validate_package(package: ApprovalPackage) -> list[str]:
    return _default.validate_package(package)
