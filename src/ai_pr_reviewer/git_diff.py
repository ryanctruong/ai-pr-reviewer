"""Collect committed Python patches without executing repository code or helpers."""

import os
from pathlib import Path
import re
import subprocess
import tempfile

from pydantic import ValidationError

from ai_pr_reviewer.models import ChangedFile, ReviewContext, SkippedFile

class GitDiffError(ValueError):
    """Git context could not be collected reliably."""

class _OutputLimitError(GitDiffError):
    """A Git response exceeded the bounded collection size."""

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

def added_line_numbers(patch: str) -> list[int]:
    added = []
    line = None
    for text in patch.split("\n"):
        match = _HUNK.match(text)
        if match:
            line = int(match.group(1))
        elif line is not None:
            if text.startswith("+"):
                added.append(line)
                line += 1
            elif text.startswith(" "):
                line += 1
    return added

def _git(repo: Path, *args: str, output_limit: int = 4_000_000) -> bytes:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_LITERAL_PATHSPECS="1", LC_ALL="C")
    command = ["git", "--no-pager", "-c", "core.fsmonitor=false", "-c", "core.attributesFile=/dev/null",
               "-c", "core.quotePath=true", "-C", str(repo), *args]
    try:
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            result = subprocess.run(command, env=env, stdout=stdout, stderr=stderr,
                                    timeout=15, check=False)
            if result.returncode:
                raise GitDiffError("Git command failed; check repository and revisions")
            stdout.seek(0)
            output = stdout.read(output_limit + 1)
            if len(output) > output_limit:
                raise _OutputLimitError("Git output exceeded collection safety limit")
            return output
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitDiffError("Git command could not complete") from exc

def _resolve(repo: Path, revision: str) -> str:
    if not revision or revision.startswith("-") or "\x00" in revision:
        raise GitDiffError("revision must be a nonempty Git revision, not an option")
    return _git(repo, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}").decode("ascii").strip()

def collect_diff(repo_path: Path, *, base: str, head: str,
                 max_input_chars: int = 60_000) -> ReviewContext:
    if type(max_input_chars) is not int or max_input_chars <= 0:
        raise ValueError("max_input_chars must be a positive integer")
    repo = repo_path.resolve()
    resolved_base, resolved_head = _resolve(repo, base), _resolve(repo, head)
    merge_base = _git(repo, "merge-base", resolved_base, resolved_head).decode("ascii").strip()
    context = ReviewContext(base_sha=merge_base, head_sha=resolved_head)
    diff_args = ("diff", "--no-ext-diff", "--no-textconv", "--no-renames")
    names = _git(repo, *diff_args, "--name-status", "-z", merge_base, resolved_head, "--")
    parts = names.split(b"\x00")
    remaining = max_input_chars
    for index in range(0, len(parts) - 1, 2):
        status, raw_path = parts[index:index + 2]
        try:
            path = raw_path.decode("utf-8")
        except UnicodeDecodeError:
            context.skipped_files.append(SkippedFile(path=repr(raw_path), reason="non-UTF-8 filename"))
            continue
        reason = None
        if path != path.strip() or "\\" in path:
            reason = "unsupported file path"
        elif status == b"D":
            reason = "deleted file"
        elif not path.endswith(".py"):
            reason = "unsupported file type"
        else:
            tree = _git(repo, "ls-tree", "-z", resolved_head, "--", path)
            if not tree.startswith((b"100644 blob ", b"100755 blob ")):
                reason = "not a regular file"
        if reason:
            context.skipped_files.append(SkippedFile(path=path, reason=reason))
            continue
        try:
            raw_patch = _git(repo, *diff_args, "--no-color", "--unified=3", merge_base, resolved_head, "--", path)
        except _OutputLimitError:
            context.skipped_files.append(SkippedFile(path=path, reason="patch exceeds collection safety limit"))
            continue
        try:
            patch = raw_patch.decode("utf-8")
        except UnicodeDecodeError:
            context.skipped_files.append(SkippedFile(path=path, reason="non-UTF-8 content"))
            continue
        if "\nBinary files " in patch or "\nGIT binary patch" in patch:
            reason = "binary content"
        elif len(patch) > remaining:
            reason = "patch exceeds remaining input budget"
        else:
            try:
                changed = ChangedFile(path=path, patch=patch, added_lines=added_line_numbers(patch))
            except ValidationError:
                reason = "unsupported file path"
            else:
                if not changed.added_lines:
                    reason = "no added lines"
                else:
                    context.changed_files.append(changed)
                    remaining -= len(patch)
        if reason:
            context.skipped_files.append(SkippedFile(path=path, reason=reason))
    return context
