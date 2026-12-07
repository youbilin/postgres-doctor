"""Project configuration loading (``.pgdoctor.toml`` + environment overrides).

Precedence, highest first: explicit CLI flags, environment variables, project
``.pgdoctor.toml``, built-in defaults. The file is discovered by walking up from
the scan target so that ``postgres-doctor scan supabase/`` inside a monorepo
still picks up the repository root configuration.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

CONFIG_FILENAME = ".pgdoctor.toml"
DEFAULT_MIN_SCORE = 80
DEFAULT_TARGET_VERSION = 16
DEFAULT_DIFF_BASE = "origin/main"

SUPPORTED_VERSIONS = tuple(range(11, 19))


@dataclass
class Config:
    """Resolved runtime configuration."""

    min_score: int = DEFAULT_MIN_SCORE
    target_version: int = DEFAULT_TARGET_VERSION
    diff_base: str = DEFAULT_DIFF_BASE
    format: str = "text"
    ignore_rules: list[str] = field(default_factory=list)
    ignore_paths: list[str] = field(default_factory=list)
    only_rules: list[str] = field(default_factory=list)
    fail_on_warning: bool = False
    include: list[str] = field(default_factory=lambda: ["**/*.sql"])
    exclude: list[str] = field(default_factory=list)
    config_path: str | None = None
    # Filled by the scanner from runners.detect_runner: per-file, per-statement or unknown.
    transaction_mode: str = "unknown"
    runner: str | None = None

    def is_rule_enabled(self, rule_id: str) -> bool:
        if rule_id in self.ignore_rules:
            return False
        if self.only_rules and rule_id not in self.only_rules:
            return False
        return True

    def to_dict(self) -> dict[str, object]:
        return {item.name: getattr(self, item.name) for item in fields(self)}


_ENV_KEYS = {
    "PG_DOCTOR_MIN_SCORE": "min_score",
    "PG_DOCTOR_TARGET_VERSION": "target_version",
    "PG_DOCTOR_DIFF_BASE": "diff_base",
    "PG_DOCTOR_FORMAT": "format",
    "PG_DOCTOR_FAIL_ON_WARNING": "fail_on_warning",
}


class ConfigError(ValueError):
    """Raised when a configuration file is malformed."""


def find_config_file(start: Path) -> Path | None:
    """Walk up from *start* looking for ``.pgdoctor.toml``."""
    current = start if start.is_dir() else start.parent
    for candidate in [current, *current.parents]:
        config = candidate / CONFIG_FILENAME
        if config.is_file():
            return config
    return None


def _coerce_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _as_str_list(value: object, key: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    raise ConfigError(f"'{key}' must be a string or an array of strings")


def load_config(path: str | Path | None = None, start: Path | None = None) -> Config:
    """Load configuration from an explicit file, discovered file, or defaults."""
    config = Config()
    resolved: Path | None = None

    if path is not None:
        resolved = Path(path)
        if not resolved.is_file():
            raise ConfigError(f"config file not found: {resolved}")
    elif start is not None:
        resolved = find_config_file(start)

    if resolved is not None:
        _apply_file(config, resolved)

    _apply_env(config)
    return config


def _apply_file(config: Config, path: Path) -> None:
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: invalid TOML: {exc}") from exc

    section = data.get("tool", {}).get("pgdoctor", data.get("pgdoctor", data))
    if not isinstance(section, dict):
        raise ConfigError(f"{path}: expected a [tool.pgdoctor] table")

    config.config_path = str(path)

    if "min_score" in section:
        config.min_score = int(section["min_score"])
    if "target_version" in section:
        config.target_version = int(section["target_version"])
    if "diff_base" in section:
        config.diff_base = str(section["diff_base"])
    if "format" in section:
        config.format = str(section["format"])
    if "fail_on_warning" in section:
        config.fail_on_warning = _coerce_bool(section["fail_on_warning"])

    config.ignore_rules = _as_str_list(section.get("ignore_rules"), "ignore_rules")
    config.only_rules = _as_str_list(section.get("only_rules"), "only_rules")
    config.ignore_paths = _as_str_list(section.get("ignore_paths"), "ignore_paths")
    config.exclude = _as_str_list(section.get("exclude"), "exclude")
    if "include" in section:
        config.include = _as_str_list(section["include"], "include") or config.include

    _validate(config, str(path))


def _apply_env(config: Config) -> None:
    for env_key, attr in _ENV_KEYS.items():
        raw = os.environ.get(env_key)
        if raw is None or raw == "":
            continue
        if attr in ("min_score", "target_version"):
            try:
                setattr(config, attr, int(raw))
            except ValueError:
                continue
        elif attr == "fail_on_warning":
            setattr(config, attr, _coerce_bool(raw))
        else:
            setattr(config, attr, raw)


def _validate(config: Config, origin: str) -> None:
    if not 0 <= config.min_score <= 100:
        raise ConfigError(f"{origin}: min_score must be between 0 and 100")
    if config.target_version not in SUPPORTED_VERSIONS:
        raise ConfigError(
            f"{origin}: target_version must be one of {SUPPORTED_VERSIONS}, got {config.target_version}"
        )
