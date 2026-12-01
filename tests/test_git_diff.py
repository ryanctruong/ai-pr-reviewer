import os
import subprocess

import pytest

from ai_pr_reviewer.git_diff import GitDiffError, added_line_numbers, collect_diff

def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True,
        env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull},
    ).stdout.decode().strip()

def commit(repo):
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "fixture")
    return git(repo, "rev-parse", "HEAD")

@pytest.fixture
def repository(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    (tmp_path / "module.py").write_text("one = 1\ntwo = 2\n")
    return tmp_path, commit(tmp_path)

def test_added_lines_across_hunks_and_no_final_newline():
    patch = (
        "--- a/test.py\n+++ b/test.py\n@@ -1,2 +1,3 @@\n one\n-old\n+new\n+extra\n"
        "@@ -20 +21 @@\n-before\n+after\n\\ No newline at end of file\n"
    )
    assert added_line_numbers(patch) == [2, 3, 21]

def test_committed_diff_ignores_worktree(repository):
    repo, base = repository
    (repo / "module.py").write_text("one = 1\ntwo = 3\nthree = 4\n")
    head = commit(repo)
    (repo / "module.py").write_text("uncommitted = True\n")
    context = collect_diff(repo, base=base, head="HEAD")
    assert (context.base_sha, context.head_sha) == (base, head)
    assert context.changed_files[0].added_lines == [2, 3]
    assert "+two = 3" in context.changed_files[0].patch
    assert "uncommitted" not in context.changed_files[0].patch

def test_merge_base_excludes_base_branch_only_changes(repository):
    repo, original = repository
    git(repo, "checkout", "-qb", "feature")
    (repo / "feature.py").write_text("value = 1\n")
    head = commit(repo)
    git(repo, "checkout", "-qb", "base", original)
    (repo / "base_only.py").write_text("value = 2\n")
    base = commit(repo)
    context = collect_diff(repo, base=base, head=head)
    assert context.base_sha == original
    assert [file.path for file in context.changed_files] == ["feature.py"]

def test_skipped_file_reasons(repository):
    repo, base = repository
    (repo / "module.py").unlink()
    (repo / "notes.txt").write_text("notes")
    (repo / "binary.py").write_bytes(b"hello\x00world")
    (repo / "encoding.py").write_bytes(b"# \xff\n")
    (repo / "link.py").symlink_to("/etc/passwd")
    commit(repo)
    context = collect_diff(repo, base=base, head="HEAD")
    assert not context.changed_files
    assert {f.path: f.reason for f in context.skipped_files} == {
        "module.py": "deleted file", "notes.txt": "unsupported file type",
        "binary.py": "binary content", "encoding.py": "non-UTF-8 content",
        "link.py": "not a regular file",
    }

def test_budget_does_not_silently_truncate(repository):
    repo, base = repository
    (repo / "module.py").write_text("x = 100\n")
    commit(repo)
    context = collect_diff(repo, base=base, head="HEAD", max_input_chars=1)
    assert not context.changed_files
    assert context.skipped_files[0].reason == "patch exceeds remaining input budget"

def test_literal_path_and_no_final_newline(repository):
    repo, base = repository
    (repo / "[test] space.py").write_text("value = 1")
    commit(repo)
    context = collect_diff(repo, base=base, head="HEAD")
    assert context.changed_files[0].path == "[test] space.py"
    assert context.changed_files[0].added_lines == [1]

def test_rename_is_delete_and_add(repository):
    repo, base = repository
    (repo / "module.py").rename(repo / "renamed.py")
    commit(repo)
    context = collect_diff(repo, base=base, head="HEAD")
    assert context.changed_files[0].path == "renamed.py"
    assert context.changed_files[0].added_lines == [1, 2]
    assert context.skipped_files[0].reason == "deleted file"

def test_empty_and_deletion_only_changes(repository):
    repo, base = repository
    assert not collect_diff(repo, base=base, head=base).changed_files
    (repo / "module.py").write_text("one = 1\n")
    commit(repo)
    context = collect_diff(repo, base=base, head="HEAD")
    assert context.skipped_files[0].reason == "no added lines"

@pytest.mark.parametrize("revision", ["--help", "", "missing-branch", "HEAD\x00"])
def test_invalid_revisions(repository, revision):
    repo, base = repository
    with pytest.raises(GitDiffError):
        collect_diff(repo, base=base, head=revision)

def test_not_a_repository(tmp_path):
    with pytest.raises(GitDiffError):
        collect_diff(tmp_path, base="main", head="HEAD")

def test_helpers_are_not_executed(repository, monkeypatch):
    repo, base = repository
    marker = repo / "executed"
    helper = repo / "helper.sh"
    helper.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 1\n')
    helper.chmod(0o755)
    git(repo, "config", "diff.external", str(helper))
    git(repo, "config", "diff.trap.textconv", str(helper))
    git(repo, "config", "core.fsmonitor", str(helper))
    (repo / ".gitattributes").write_text("*.py diff=trap\n")
    (repo / "module.py").write_text("changed = True\n")
    git(repo, "-c", "core.fsmonitor=false", "add", ".")
    git(repo, "-c", "core.fsmonitor=false", "commit", "-qm", "fixture")
    monkeypatch.setenv("GIT_EXTERNAL_DIFF", str(helper))
    assert collect_diff(repo, base=base, head="HEAD").changed_files
    assert not marker.exists()

def test_unicode_line_separator_is_not_a_source_newline():
    assert added_line_numbers("@@ -0,0 +1,2 @@\n+value = '\u2028+text'\n+next = 1\n") == [1, 2]

def test_total_budget_applies_across_files(repository):
    repo, base = repository
    (repo / "a.py").write_text("a = 1\n")
    (repo / "b.py").write_text("b = 2\n")
    commit(repo)
    full = collect_diff(repo, base=base, head="HEAD")
    first_size = len(full.changed_files[0].patch)
    limited = collect_diff(repo, base=base, head="HEAD", max_input_chars=first_size)
    assert [f.path for f in limited.changed_files] == ["a.py"]
    assert limited.skipped_files[0].path == "b.py"

def test_timeout_becomes_domain_error(repository, monkeypatch):
    repo, base = repository

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("git", 15)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(GitDiffError, match="could not complete"):
        collect_diff(repo, base=base, head="HEAD")

def test_oversized_patch_is_reported_as_skipped(repository, monkeypatch):
    import ai_pr_reviewer.git_diff as module

    repo, base = repository
    (repo / "module.py").write_text("changed = True\n")
    commit(repo)
    original = module._git

    def bounded(repo, *args, **kwargs):
        if "--unified=3" in args:
            raise module._OutputLimitError("too large")
        return original(repo, *args, **kwargs)

    monkeypatch.setattr(module, "_git", bounded)
    context = collect_diff(repo, base=base, head="HEAD")
    assert not context.changed_files
    assert context.skipped_files[0].reason == "patch exceeds collection safety limit"
