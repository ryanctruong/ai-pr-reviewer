import pytest

from ai_pr_reviewer.models import (
    AgentResult, ChangedFile, Finding, ReviewContext, Severity, SkippedFile,
)
from ai_pr_reviewer.validator import validate_findings


def finding(**overrides):
    return Finding(**{
        "path": "src/service.py", "line": 12, "severity": Severity.HIGH,
        "title": "Handle empty results", "explanation": "Empty results raise IndexError.",
        "evidence": "return results[0]", "suggested_remedy": "Check for empty results.",
        **overrides,
    })


@pytest.fixture
def context():
    return ReviewContext(
        base_sha="a" * 40, head_sha="b" * 40,
        changed_files=[ChangedFile(path="src/service.py", patch="", added_lines=[12, 15])],
        skipped_files=[SkippedFile(path="skipped.py", reason="input budget")],
    )


def test_valid_findings_preserve_inputs_and_order(context):
    findings = [finding(line=15), finding()]
    result = AgentResult(status="completed", findings=findings)
    original = result.model_dump()
    report = validate_findings(context, result, max_findings=5)
    assert report.accepted_findings == findings
    assert report.rejected_findings == []
    assert report.context == context
    assert report.result.model_dump() == original
    assert result.model_dump() == original


def test_rejects_unknown_skipped_and_non_added_locations(context):
    findings = [finding(path="missing.py"), finding(path="skipped.py"), finding(line=13)]
    report = validate_findings(context, AgentResult(status="completed", findings=findings), max_findings=5)
    assert report.accepted_findings == []
    assert [item.finding for item in report.rejected_findings] == findings
    assert [item.reason for item in report.rejected_findings] == [
        "file is not included in the review context",
        "file is not included in the review context",
        "line is not an added line in the reviewed diff",
    ]


def test_duplicates_normalize_title_but_keep_distinct_issues(context):
    first = finding()
    duplicate = finding(title="HANDLE   empty RESULTS", severity=Severity.LOW)
    distinct = finding(title="Validate the result type")
    other_line = finding(line=15)
    report = validate_findings(
        context, AgentResult(status="completed", findings=[first, duplicate, distinct, other_line]),
        max_findings=5,
    )
    assert report.accepted_findings == [first, distinct, other_line]
    assert report.rejected_findings[0].finding == duplicate
    assert report.rejected_findings[0].reason == "duplicate finding"


def test_invalid_and_duplicate_findings_do_not_consume_limit(context):
    first, second = finding(), finding(line=15)
    overflow = finding(title="Another issue")
    report = validate_findings(
        context, AgentResult(status="completed", findings=[
            finding(path="missing.py"), first, first, second, overflow,
        ]), max_findings=2,
    )
    assert report.accepted_findings == [first, second]
    assert [item.reason for item in report.rejected_findings] == [
        "file is not included in the review context", "duplicate finding", "finding limit reached",
    ]


@pytest.mark.parametrize("status,error", [
    ("completed", None), ("incomplete", "Budget exhausted"), ("failed", "API failure"),
])
def test_empty_results_preserve_execution_status(context, status, error):
    result = AgentResult(status=status, error=error)
    report = validate_findings(context, result, max_findings=5)
    assert report.result == result
    assert report.accepted_findings == report.rejected_findings == []


def test_incomplete_results_can_contain_valid_findings(context):
    result = AgentResult(status="incomplete", error="Budget exhausted", findings=[finding()])
    report = validate_findings(context, result, max_findings=5)
    assert report.accepted_findings == result.findings
    assert report.result.status == "incomplete"


@pytest.mark.parametrize("limit", [0, -1, True, 1.5, "5"])
def test_invalid_limit(context, limit):
    with pytest.raises(ValueError, match="positive integer"):
        validate_findings(context, AgentResult(status="completed"), max_findings=limit)
