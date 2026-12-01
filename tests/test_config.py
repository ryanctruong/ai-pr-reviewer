from pathlib import Path

import pytest

from ai_pr_reviewer.config import ConfigError, ReviewConfig, load_config

def test_missing_and_empty_use_defaults(tmp_path):
    assert load_config(tmp_path) == ReviewConfig()
    (tmp_path / ".ai-reviewer.yaml").write_text("# defaults\n")
    assert load_config(tmp_path) == ReviewConfig()

def test_nested_overrides_preserve_defaults(tmp_path):
    (tmp_path / ".ai-reviewer.yaml").write_text(
        "version: 1\nmodel: test-model\ninstructions: Check error paths\n"
        "limits:\n  max_findings: 3\n  timeout_seconds: 20\n"
    )
    config = load_config(tmp_path)
    assert config.model == "test-model"
    assert config.limits.max_findings == 3
    assert config.limits.timeout_seconds == 20
    assert config.limits.max_retries == 2

@pytest.mark.parametrize("content", [
    "unknown: true", "limits:\n  max_finding: 2", "version: 2",
    "version: true", "version: 1.0",
    "reviewer: react", "model: ' '", "limits:\n  max_findings: 0",
    "limits:\n  max_findings: true", "limits:\n  max_findings: '3'",
    "limits:\n  timeout_seconds: .inf", "limits:\n  max_retries: -1",
    "[python]", "model: [", "!!python/object:os.system {}",
    "model: first\nmodel: second", "limits:\n  max_retries: 1\n  max_retries: 2",
    "1: value", "limits: &loop\n  limits: *loop",
])
def test_invalid_configuration_is_rejected(tmp_path, content):
    (tmp_path / ".ai-reviewer.yaml").write_text(content)
    with pytest.raises(ConfigError):
        load_config(tmp_path)

def test_explicit_path_must_exist(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path, config_path=Path("missing.yaml"))

def test_explicit_relative_path(tmp_path):
    (tmp_path / "custom.yaml").write_text("model: custom")
    assert load_config(tmp_path, config_path=Path("custom.yaml")).model == "custom"

@pytest.mark.parametrize("raw", [b"x" * 65_537, b"\xff"])
def test_input_limits_and_encoding(tmp_path, raw):
    (tmp_path / ".ai-reviewer.yaml").write_bytes(raw)
    with pytest.raises(ConfigError):
        load_config(tmp_path)

def test_defaults_do_not_share_mutable_state():
    first, second = ReviewConfig(), ReviewConfig()
    first.limits.max_findings = 2
    assert second.limits.max_findings == 5
