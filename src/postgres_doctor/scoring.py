"""Deterministic scoring: turn findings into a 0-100 health score.

Design notes
------------
* Every rule declares a base penalty.
* Repeated hits of the same rule in the same file get diminishing weight:
  the 1st and 2nd count in full, the 3rd at 50%, the 4th at 25%, the rest at
  10%. A migration with forty ``SELECT *`` lines should not read as 0/100 while
  a single lock-table bug reads as 80/100.
* A rule may cap its own contribution per file, so a single noisy pattern can
  never flatten the entire score.
* Scores are deterministic: findings are always processed in a stable order.
"""

from __future__ import annotations

from collections import defaultdict

from postgres_doctor.models import DiagnosisReport, FileReport, Finding, grade_for
from postgres_doctor.rules.base import RuleMeta

_REPEAT_WEIGHTS = (1.0, 1.0, 0.5, 0.25, 0.1)


def _weight(occurrence: int) -> float:
    return _REPEAT_WEIGHTS[min(occurrence, len(_REPEAT_WEIGHTS) - 1)]


def _rule_contribution(findings: list[Finding], meta: RuleMeta | None) -> float:
    total = 0.0
    for occurrence, finding in enumerate(findings):
        total += finding.penalty * _weight(occurrence)
    if meta is not None:
        total = min(total, meta.effective_cap)
    return total


def score_findings(findings: list[Finding], metas: dict[str, RuleMeta]) -> int:
    """Return a clamped 0-100 score for an arbitrary finding set."""
    if not findings:
        return 100
    grouped: dict[tuple[str, str], list[Finding]] = defaultdict(list)
    for finding in sorted(findings, key=lambda item: item.sort_key()):
        grouped[(finding.file, finding.rule_id)].append(finding)

    penalty = sum(_rule_contribution(items, metas.get(rule_id)) for (_, rule_id), items in grouped.items())
    score = int(round(100 - penalty))
    return max(0, min(100, score))


def file_score(findings: list[Finding], metas: dict[str, RuleMeta]) -> int:
    return score_findings(findings, metas)


def build_report(
    per_file: dict[str, list[Finding]],
    *,
    min_score: int,
    metas: dict[str, RuleMeta],
    fail_on_warning: bool = False,
    skipped_files: list[str] | None = None,
    scanned_paths: list[str] | None = None,
) -> DiagnosisReport:
    """Assemble the aggregate report from per-file finding lists."""
    all_findings: list[Finding] = []
    file_reports: list[FileReport] = []
    for file_path in sorted(per_file):
        findings = sorted(per_file[file_path], key=lambda item: item.sort_key())
        all_findings.extend(findings)
        file_reports.append(
            FileReport(file=file_path, score=file_score(findings, metas), findings=findings)
        )

    all_findings.sort(key=lambda item: item.sort_key())
    score = score_findings(all_findings, metas)
    passed = score >= min_score
    if fail_on_warning and any(item.severity == "warning" for item in all_findings):
        passed = False

    return DiagnosisReport(
        scanned_files=len(per_file),
        findings=all_findings,
        score=score,
        passed=passed,
        files=file_reports,
        min_score=min_score,
        skipped_files=skipped_files or [],
        scanned_paths=scanned_paths or [],
    )


__all__ = ["score_findings", "file_score", "build_report", "grade_for"]
