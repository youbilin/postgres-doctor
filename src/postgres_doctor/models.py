"""Data models for PostgreSQL diagnosis findings and 0-100 health reports."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

Severity = Literal["error", "warning", "info"]

SEVERITY_ORDER: dict[str, int] = {"error": 0, "warning": 1, "info": 2}
SEVERITY_WEIGHT: dict[str, int] = {"error": 3, "warning": 2, "info": 1}


@dataclass(frozen=True)
class Finding:
    """One deterministic rule violation anchored to a source location."""

    rule_id: str
    severity: Severity
    file: str
    line: int
    column: int
    message: str
    suggestion: str
    penalty: int
    title: str = ""
    snippet: str = ""

    def sort_key(self) -> tuple[str, int, int, str]:
        return (self.file, self.line, self.column, self.rule_id)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class FileReport:
    """Per-file score, used for the table view and diff gating."""

    file: str
    score: int
    findings: list[Finding] = field(default_factory=list)

    @property
    def errors(self) -> int:
        return sum(1 for item in self.findings if item.severity == "error")

    @property
    def warnings(self) -> int:
        return sum(1 for item in self.findings if item.severity == "warning")

    def to_dict(self) -> dict[str, object]:
        return {
            "file": self.file,
            "score": self.score,
            "errors": self.errors,
            "warnings": self.warnings,
        }


def grade_for(score: int) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"


@dataclass
class DiagnosisReport:
    """Aggregate result of scanning one or more SQL files."""

    scanned_files: int
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    passed: bool = True
    files: list[FileReport] = field(default_factory=list)
    min_score: int = 80
    skipped_files: list[str] = field(default_factory=list)
    scanned_paths: list[str] = field(default_factory=list)
    runner: str | None = None
    transaction_mode: str = "unknown"

    @property
    def error_count(self) -> int:
        return sum(1 for item in self.findings if item.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for item in self.findings if item.severity == "warning")

    @property
    def info_count(self) -> int:
        return sum(1 for item in self.findings if item.severity == "info")

    @property
    def grade(self) -> str:
        return grade_for(self.score)

    @property
    def rules_triggered(self) -> list[str]:
        seen: list[str] = []
        for item in self.findings:
            if item.rule_id not in seen:
                seen.append(item.rule_id)
        return seen

    def to_dict(self) -> dict[str, object]:
        return {
            "scanned_files": self.scanned_files,
            "score": self.score,
            "grade": self.grade,
            "passed": self.passed,
            "min_score": self.min_score,
            "errors": self.error_count,
            "warnings": self.warning_count,
            "infos": self.info_count,
            "scanned_paths": self.scanned_paths,
            "skipped_files": self.skipped_files,
            "runner": self.runner,
            "transaction_mode": self.transaction_mode,
            "findings": [item.to_dict() for item in self.findings],
            "files": [item.to_dict() for item in self.files],
        }
