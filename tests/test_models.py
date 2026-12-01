import pytest
from pydantic import ValidationError

from ai_pr_reviewer.models import (
    AgentOutput, AgentResult, ChangedFile, Finding, ReviewContext, ReviewReport,
    Severity, Usage,
)

def finding(**overrides):
    return Finding(**{
        "path": "src/service.py", "line": 12, "severity": Severity.HIGH,
        "title": "Handle an empty result", "explanation": "An empty list raises IndexError.",
        "evidence": "return results[0]", "suggested_remedy": "Handle the empty case.",
        **overrides,
    })

@pytest.mark.parametrize("overrides", [
    {"line": 0}, {"line": True}, {"line": "12"}, {"title": " "},
    {"evidence": ""}, {"path": "../secret"}, {"path": "/tmp/secret"},
    {"path": "src/../../secret"}, {"path": "src\\secret"}, {"path": "."},
    {"unexpected": "field"},
])
def test_invalid_findings(overrides):
    with pytest.raises(ValidationError):
        finding(**overrides)

def test_empty_success_and_explicit_failure():
    assert AgentOutput(findings=[]).findings == []
    assert AgentResult(status="completed").findings == []
    assert AgentResult(status="failed", error="Request timed out").error
    assert AgentResult(status="incomplete", error="Budget exhausted", findings=[finding()]).findings

@pytest.mark.parametrize("values", [
    {"status": "failed"}, {"status": "incomplete"},
    {"status": "completed", "error": "timeout"},
    {"status": "failed", "error": "timeout", "findings": [finding()]},
])
def test_status_consistency(values):
    with pytest.raises(ValidationError):
        AgentResult(**values)

def test_json_round_trip():
    report = ReviewReport(
        context=ReviewContext(base_sha="a" * 40, head_sha="b" * 40,
                              changed_files=[ChangedFile(path="src/service.py", patch="", added_lines=[12])]),
        result=AgentResult(status="completed", findings=[finding()]),
        accepted_findings=[finding()],
    )
    assert ReviewReport.model_validate_json(report.model_dump_json()) == report

@pytest.mark.parametrize("lines", [[0], [-1], [2, 2], [True]])
def test_added_line_validation(lines):
    with pytest.raises(ValidationError):
        ChangedFile(path="a.py", patch="", added_lines=lines)

@pytest.mark.parametrize("values", [
    {"input_tokens": -1}, {"llm_calls": True}, {"latency_seconds": float("nan")},
    {"estimated_cost_usd": -0.1},
])
def test_usage_validation(values):
    with pytest.raises(ValidationError):
        Usage(**values)

def test_revision_must_be_resolved():
    with pytest.raises(ValidationError):
        ReviewContext(base_sha="main", head_sha="HEAD")
