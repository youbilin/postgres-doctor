"""Data models for PostgreSQL diagnosis findings and 0-100 health reports."""

from dataclasses import asdict, dataclass, field
from typing import Literal

Severity = Literal["error", "warning", "info"]


@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: Severity
    file: str
    line: int
    message: str
    suggestion: str
    penalty: int


@dataclass
class DiagnosisReport:
    scanned_files: int
    findings: list[Finding] = field(default_factory=list)
    score: int = 100
    passed: bool = True

    def to_dict(self) -> dict[str, object]:
        return {
            "scanned_files": self.scanned_files,
            "score": self.score,
            "passed": self.passed,
            "findings": [asdict(item) for item in self.findings],
        }
