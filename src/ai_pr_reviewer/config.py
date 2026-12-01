"""Load trusted repository configuration without resolving credentials."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, ValidationError, field_validator

from ai_pr_reviewer.models import NonEmptyText, StrictModel

class ExecutionLimits(StrictModel):
    max_input_chars: int = Field(default=60_000, gt=0, le=1_000_000)
    max_output_tokens: int = Field(default=4_000, gt=0, le=32_000)
    timeout_seconds: float = Field(default=60.0, gt=0, le=600, allow_inf_nan=False)
    max_retries: int = Field(default=2, ge=0, le=5)
    max_findings: int = Field(default=5, ge=1, le=20)

class ReviewConfig(StrictModel):
    version: Literal[1] = 1
    model: NonEmptyText | None = None
    reviewer: Literal["python"] = "python"
    instructions: str = Field(default="", max_length=10_000)
    limits: ExecutionLimits = Field(default_factory=ExecutionLimits)

    @field_validator("version", mode="before")
    @classmethod
    def integer_version(cls, value: object) -> object:
        # Literal[1] alone accepts True and 1.0 because they compare equal to 1.
        if type(value) is not int:
            raise ValueError("version must be an integer")
        return value

class ConfigError(ValueError):
    """Configuration could not be read or validated."""

class _UniqueKeyLoader(yaml.SafeLoader):
    """Safe YAML with duplicate keys rejected instead of silently overwritten."""

def _mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode) -> dict:
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if not isinstance(key, str):
            raise ConfigError("configuration keys must be strings")
        if key in result:
            raise ConfigError(f"duplicate configuration key: {key}")
        result[key] = loader.construct_object(value_node, deep=True)
    return result

_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)

def load_config(repo_path: Path, *, config_path: Path | None = None) -> ReviewConfig:
    """Use defaults if the conventional file is absent; explicit paths must exist.

    Relative explicit paths are resolved under repo_path. Callers are responsible
    for selecting a trusted configuration revision in future GitHub execution.
    """
    path = config_path if config_path is not None else Path(".ai-reviewer.yaml")
    if not path.is_absolute():
        path = repo_path / path
    try:
        # Bound input before parsing; YAML is configuration, not a data store.
        with path.open("rb") as stream:
            raw = stream.read(65_537)
        if len(raw) > 65_536:
            raise ConfigError(f"configuration exceeds 64 KiB: {path}")
        data = yaml.load(raw.decode("utf-8"), Loader=_UniqueKeyLoader)
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise ConfigError("configuration must be a YAML mapping")
        return ReviewConfig.model_validate(data)
    except FileNotFoundError as exc:
        if config_path is None:
            return ReviewConfig()
        raise ConfigError(f"configuration file not found: {path}") from exc
    except (OSError, UnicodeError, yaml.YAMLError, ValidationError, RecursionError) as exc:
        # Avoid echoing raw configuration values, which might contain secrets.
        raise ConfigError(f"invalid or unreadable configuration: {path} ({type(exc).__name__})") from exc
