"""Provider-independent contracts for the review pipeline.

These models validate structure. Diff locations and factual correctness require
separate validation against the reviewed revision.
"""

from enum import Enum
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
RevisionSHA = Annotated[str, StringConstraints(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, validate_assignment=True)

class Severity(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

class Finding(StrictModel):
    path: NonEmptyText
    line: int = Field(gt=0)
    severity: Severity
    title: NonEmptyText
    explanation: NonEmptyText
    evidence: NonEmptyText
    suggested_remedy: NonEmptyText

    @field_validator("path")
    @classmethod
    def relative_path(cls, value: str) -> str:
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or "\\" in value or "\x00" in value or value == ".":
            raise ValueError("path must be a repository-relative POSIX file path")
        return value

class ChangedFile(StrictModel):
    path: NonEmptyText
    patch: str
    added_lines: list[int] = Field(default_factory=list)

    _relative_path = field_validator("path")(Finding.relative_path.__func__)

    @field_validator("added_lines")
    @classmethod
    def positive_unique_lines(cls, value: list[int]) -> list[int]:
        if any(line <= 0 for line in value) or len(value) != len(set(value)):
            raise ValueError("added lines must be positive and unique")
        return value

class SkippedFile(StrictModel):
    path: NonEmptyText
    reason: NonEmptyText

class ReviewContext(StrictModel):
    base_sha: RevisionSHA
    head_sha: RevisionSHA
    changed_files: list[ChangedFile] = Field(default_factory=list)
    skipped_files: list[SkippedFile] = Field(default_factory=list)

class Usage(StrictModel):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    llm_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    latency_seconds: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    estimated_cost_usd: float | None = Field(default=None, ge=0, allow_inf_nan=False)

class AgentOutput(StrictModel):
    """The model returns findings only; application code owns execution status."""

    findings: list[Finding]

class AgentResult(StrictModel):
    status: Literal["completed", "incomplete", "failed"]
    findings: list[Finding] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    error: NonEmptyText | None = None

    @model_validator(mode="after")
    def consistent_status(self) -> "AgentResult":
        if self.status == "completed" and self.error is not None:
            raise ValueError("completed results cannot contain an error")
        if self.status != "completed" and self.error is None:
            raise ValueError("incomplete or failed results require an error")
        if self.status == "failed" and self.findings:
            raise ValueError("failed results cannot contain findings")
        return self

class RejectedFinding(StrictModel):
    finding: Finding
    reason: NonEmptyText

class ReviewReport(StrictModel):
    context: ReviewContext
    result: AgentResult
    accepted_findings: list[Finding] = Field(default_factory=list)
    rejected_findings: list[RejectedFinding] = Field(default_factory=list)
