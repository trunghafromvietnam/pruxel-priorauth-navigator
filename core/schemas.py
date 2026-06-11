"""Pydantic schemas shared across agents and the orchestration layer.

These models double as ADK `output_schema` definitions, so the field names and
descriptions are written to guide Gemini's structured output. ID fields that the
model occasionally leaves null (especially on incomplete cases) are Optional so
one missing id never crashes a run.
"""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field


# --- 1. Clinical extraction (clinical_agent) --------------------------------

class RequestedProcedure(BaseModel):
    name: str
    cpt_code: Optional[str] = None
    body_site: Optional[str] = None


class Diagnosis(BaseModel):
    description: str
    icd10_code: Optional[str] = None
    source_span: Optional[str] = None


class ClinicalFact(BaseModel):
    fact: str
    category: Literal[
        "symptom", "prior_treatment", "imaging",
        "measurement", "duration", "comorbidity", "other",
    ]
    present: bool
    value: Optional[str] = None
    date_or_duration: Optional[str] = None
    source_span: Optional[str] = None
    confidence: float = Field(default=1.0, ge=0, le=1)


class ClinicalExtraction(BaseModel):
    case_id: Optional[str] = None
    requested_procedure: RequestedProcedure
    diagnoses: List[Diagnosis] = Field(default_factory=list)
    clinical_facts: List[ClinicalFact] = Field(default_factory=list)
    extraction_confidence: float = Field(ge=0, le=1)
    warnings: List[str] = Field(default_factory=list)


# --- 2. Policy requirements (validated from policy_agent output) ------------

class PolicyCriterion(BaseModel):
    criterion_id: Optional[str] = None
    description: str
    requirement_type: Literal["required", "conditional", "informational"]
    condition: Optional[str] = None
    policy_excerpt: Optional[str] = None
    expected_evidence: Optional[str] = None


class PolicyRequirements(BaseModel):
    policy_id: Optional[str] = None
    payer: str
    plan: Optional[str] = None
    procedure: str
    policy_version: Optional[str] = None
    effective_date: Optional[str] = None
    criteria: List[PolicyCriterion] = Field(default_factory=list)


# --- 3. Combined case assessment (decision_agent) ---------------------------

class CriterionEvaluation(BaseModel):
    criterion_id: Optional[str] = None
    verdict: Literal["met", "not_met", "unclear"]
    supporting_fact: Optional[str] = None
    rationale: str
    is_required: bool


class GapAnalysis(BaseModel):
    evaluations: List[CriterionEvaluation] = Field(default_factory=list)
    readiness_score: float = Field(ge=0, le=1)
    required_unmet_count: int = Field(ge=0)


class Justification(BaseModel):
    criterion_id: Optional[str] = None
    statement: str
    evidence_ref: Optional[str] = None


class OutstandingItem(BaseModel):
    criterion_id: Optional[str] = None
    needed: str
    priority: Literal["high", "medium", "low"]


class AuthorizationPacket(BaseModel):
    letter_body: str
    justifications: List[Justification] = Field(default_factory=list)
    outstanding_items: List[OutstandingItem] = Field(default_factory=list)
    attachments_suggested: List[str] = Field(default_factory=list)


class Blocker(BaseModel):
    criterion_id: Optional[str] = None
    issue: str
    severity: Literal["blocking", "advisory"]


class DecisionReport(BaseModel):
    recommendation: Literal["ready_to_submit", "submit_with_caveats", "not_ready"]
    approval_likelihood: Literal["high", "moderate", "low", "unknown"]
    blockers: List[Blocker] = Field(default_factory=list)
    rationale: str


class CaseAssessment(BaseModel):
    """Decision agent output: gap analysis + packet + decision in one object."""
    case_id: Optional[str] = None
    gap_analysis: GapAnalysis
    authorization_packet: AuthorizationPacket
    decision_report: DecisionReport