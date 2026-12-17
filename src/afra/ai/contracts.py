"""Validated contracts for each investigation stage; no executable payloads."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

Text = Annotated[str, Field(max_length=2000)]
EvidenceID = Annotated[str, Field(pattern=r"^ev_[a-f0-9]{16}$")]
HypothesisID = Annotated[str, Field(pattern=r"^h[1-5]$")]
Category = Literal[
    "locator_ambiguity",
    "actionability",
    "synchronization",
    "navigation_state",
    "network_dependency",
    "test_data",
    "browser_environment",
    "application_defect",
    "test_implementation",
    "infrastructure",
    "unknown",
]
Verdict = Literal["REPRODUCED", "NOT_REPRODUCED", "INCONCLUSIVE"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class FailureInput(Contract):
    failure_id: str
    report_id: str
    category: str
    signature_hash: str | None
    failure_mode_hash: str | None
    evidence: dict[str, JsonValue]
    report_stats: dict[str, JsonValue] = Field(default_factory=dict)


class Evidence(Contract):
    id: EvidenceID
    source_failure_id: str
    source_path: str
    field: str
    value: Text
    nature: Literal["observed", "derived", "metadata_only"]
    truncated: bool = False


class EvidenceCollection(Contract):
    items: tuple[Evidence, ...] = Field(max_length=40)
    missing: tuple[str, ...] = Field(max_length=40)
    limitations: tuple[str, ...] = Field(max_length=20)


FindingCategory = Literal[
    "timeout",
    "locator_resolution",
    "strict_mode",
    "assertion",
    "navigation",
    "execution_interruption",
    "network",
    "insufficient_evidence",
    "unknown",
]
DiagnosisStatus = Literal["not_attempted", "completed", "unavailable", "rejected"]
FindingCertainty = Literal["explicit_signal", "normalized_label", "insufficient"]


class DiagnosticFinding(Contract):
    id: str = Field(pattern=r"^df_[a-f0-9]{16}$")
    category: FindingCategory
    supporting: tuple[EvidenceID, ...] = Field(max_length=3)
    explanation: Text
    certainty: FindingCertainty
    limitations: tuple[Text, ...] = Field(min_length=1, max_length=4)


class HistoricalMatch(Contract):
    failure_id: str
    report_id: str
    method: Literal["signature", "failure_mode", "metadata"]
    score: float = Field(ge=0, le=1)
    reasons: tuple[Text, ...] = Field(max_length=8)
    message_similarity: float = Field(ge=0, le=1)
    stack_similarity: float = Field(ge=0, le=1)
    environment: Literal["matching_project_label", "different_project_label", "unknown"]
    prior_verdict: Verdict | None = None


class RetrievalResult(Contract):
    matches: tuple[HistoricalMatch, ...] = Field(max_length=5)
    considered: int = Field(ge=0, le=100)
    limitation: str = "Bounded candidate retrieval; matches do not establish identical root cause."


class Hypothesis(Contract):
    id: HypothesisID
    title: str = Field(min_length=1, max_length=160)
    explanation: Text
    category: Category
    supporting: tuple[EvidenceID, ...] = Field(max_length=12)
    contradicting: tuple[EvidenceID, ...] = Field(max_length=12)
    missing_evidence: tuple[Text, ...] = Field(max_length=8)
    confidence: float = Field(ge=0, le=1)
    ranking_rationale: Text
    validation_approach: Text
    unsupported: bool

    @model_validator(mode="after")
    def grounded(self) -> "Hypothesis":
        if not self.supporting and not self.unsupported:
            raise ValueError("Evidence-backed hypothesis requires citations")
        if set(self.supporting) & set(self.contradicting):
            raise ValueError("Evidence cannot both support and contradict the same claim")
        return self


class HypothesisBatch(Contract):
    hypotheses: tuple[Hypothesis, ...] = Field(min_length=1, max_length=5)


class ProviderInput(Contract):
    evidence: EvidenceCollection
    history: RetrievalResult
    source_category: str
    findings: tuple[DiagnosticFinding, ...] = Field(default=(), max_length=9)


class Usage(Contract):
    input_units: int | None = Field(default=None, ge=0)
    output_units: int | None = Field(default=None, ge=0)
    unit: Literal["tokens", "not_reported"] = "not_reported"


class ProviderResponse(Contract):
    provider: str = Field(max_length=120)
    content: str = Field(max_length=32000)
    usage: Usage = Field(default_factory=Usage)


RecipeID = Literal["review_timeout", "compare_retries", "compare_browsers", "inspect_locator"]


class ExperimentPlan(Contract):
    id: str = Field(pattern=r"^ex_[a-f0-9]{16}$")
    recipe: RecipeID
    description: Text
    hypotheses: tuple[HypothesisID, ...] = Field(min_length=1, max_length=5)
    evidence_ids: tuple[EvidenceID, ...] = Field(max_length=40)
    required_inputs: tuple[str, ...]
    preconditions: tuple[str, ...]
    timeout_seconds: float = Field(gt=0, le=2)
    max_items: int = Field(ge=1, le=100)
    expected_observations: str
    safety: Literal["stored_evidence_only"] = "stored_evidence_only"
    available: bool
    unavailable_reason: str | None = None


class ExperimentResult(Contract):
    experiment_id: str
    status: Literal["completed", "failed", "unavailable", "cancelled"]
    started_at: datetime
    finished_at: datetime
    approved_by: str
    observations: tuple[Text, ...] = Field(max_length=20)
    evidence_ids: tuple[EvidenceID, ...] = Field(max_length=40)
    error_code: str | None = None
    executed_test: bool = False
    observed_signature: str | None = None
    observed_test_key: str | None = None
    test_passed: bool = False


class Evaluation(Contract):
    verdict: Verdict
    rationale: str
    experiment_ids: tuple[str, ...]
    matching_criteria: str
    uncertainty: tuple[str, ...]


StageName = Literal[
    "evidence", "history", "hypotheses", "planning", "execution", "evaluation", "report"
]


class StageRecord(Contract):
    name: StageName
    status: Literal["pending", "running", "completed", "failed", "cancelled"] = "pending"
    started_at: datetime | None = None
    finished_at: datetime | None = None
    evidence_ids: tuple[EvidenceID, ...] = ()
    error_code: str | None = None


class InvestigationDocument(Contract):
    stages: tuple[StageRecord, ...]
    evidence: EvidenceCollection | None = None
    findings: tuple[DiagnosticFinding, ...] = Field(default=(), max_length=9)
    diagnosis_status: DiagnosisStatus | None = None
    history: RetrievalResult | None = None
    hypotheses: HypothesisBatch | None = None
    plans: tuple[ExperimentPlan, ...] = Field(default=(), max_length=4)
    results: tuple[ExperimentResult, ...] = Field(default=(), max_length=4)
    evaluation: Evaluation | None = None
    provider: str | None = None
    usage: Usage = Field(default_factory=Usage)
    report: dict[str, JsonValue] | None = None
