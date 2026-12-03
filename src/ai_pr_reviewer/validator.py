"""Check structured findings against the collected diff without repository access."""

from ai_pr_reviewer.models import AgentResult, RejectedFinding, ReviewContext, ReviewReport


def validate_findings(
    context: ReviewContext, result: AgentResult, *, max_findings: int
) -> ReviewReport:
    """Keep valid findings in input order and record why others were rejected.

    Callers pass config.limits.max_findings. Pydantic owns structural validation;
    this function checks locations, simple duplicates, and the report limit.
    It does not verify the factual correctness of a finding's evidence.
    """
    if type(max_findings) is not int or max_findings <= 0:
        raise ValueError("max_findings must be a positive integer")

    added_lines: dict[str, set[int]] = {}
    for changed_file in context.changed_files:
        added_lines.setdefault(changed_file.path, set()).update(changed_file.added_lines)

    report = ReviewReport(context=context, result=result)
    seen: set[tuple[str, int, str]] = set()
    for finding in result.findings:
        key = (finding.path, finding.line, " ".join(finding.title.casefold().split()))
        reason = None
        if finding.path not in added_lines:
            reason = "file is not included in the review context"
        elif finding.line not in added_lines[finding.path]:
            reason = "line is not an added line in the reviewed diff"
        elif key in seen:
            reason = "duplicate finding"
        else:
            seen.add(key)
            if len(report.accepted_findings) >= max_findings:
                reason = "finding limit reached"

        if reason is not None:
            report.rejected_findings.append(RejectedFinding(finding=finding, reason=reason))
        else:
            report.accepted_findings.append(finding)

    return report
