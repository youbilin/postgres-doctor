"""File discovery and deterministic 0-100 health scoring engine."""

from pathlib import Path

from postgres_doctor.models import DiagnosisReport, Finding
from postgres_doctor.rules import ALL_RULES


def _collect_sql_files(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    if not target.exists():
        return []
    return sorted(p for p in target.rglob("*.sql") if p.is_file())


def scan_sql_text(file_label: str, sql_text: str, min_score: int = 80) -> DiagnosisReport:
    """Run all rules against an in-memory SQL string."""
    findings: list[Finding] = []
    for checker in ALL_RULES:
        findings.extend(checker(file_label, sql_text))

    total_penalty = sum(item.penalty for item in findings)
    score = max(0, 100 - total_penalty)
    return DiagnosisReport(
        scanned_files=1,
        findings=findings,
        score=score,
        passed=score >= min_score,
    )


def scan_path(path: str | Path, min_score: int = 80) -> DiagnosisReport:
    """Scan a SQL file or directory tree and produce a 0-100 DiagnosisReport."""
    target = Path(path)
    files = _collect_sql_files(target)
    findings: list[Finding] = []

    for sql_file in files:
        content = sql_file.read_text(encoding="utf-8")
        for checker in ALL_RULES:
            findings.extend(checker(str(sql_file), content))

    total_penalty = sum(item.penalty for item in findings)
    score = max(0, 100 - total_penalty)
    return DiagnosisReport(
        scanned_files=len(files),
        findings=findings,
        score=score,
        passed=score >= min_score,
    )
