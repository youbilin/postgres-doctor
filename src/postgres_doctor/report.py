"""Deterministic report rendering: text, JSON, Markdown and GitHub annotations.

All renderers are pure functions over a ``DiagnosisReport``, so the CLI, the
GitHub Action and the tests share exactly one formatting path.
"""

from __future__ import annotations

import json
from collections import Counter

from postgres_doctor.models import DiagnosisReport, Finding

_ANSI = {
    "reset": "\033[0m",
    "bold": "\033[1m",
    "dim": "\033[2m",
    "red": "\033[31m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "blue": "\033[36m",
    "magenta": "\033[35m",
}

_SEVERITY_COLOR = {"error": "red", "warning": "yellow", "info": "blue"}

_GRADE_BADGE = {
    "A": "\033[42;30m A \033[0m",
    "B": "\033[42;30m B \033[0m",
    "C": "\033[43;30m C \033[0m",
    "D": "\033[41;37m D \033[0m",
    "F": "\033[41;37m F \033[0m",
}


def _paint(text: str, color: str, enabled: bool) -> str:
    if not enabled:
        return text
    return f"{_ANSI[color]}{text}{_ANSI['reset']}"


def render_json(report: DiagnosisReport) -> str:
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False)


def render_sarif(report: DiagnosisReport, tool_version: str = "0.2.0") -> str:
    """SARIF 2.1.0 output for GitHub code scanning."""
    from postgres_doctor.rules import RULE_METAS

    results = []
    for finding in report.findings:
        meta = RULE_METAS.get(finding.rule_id)
        results.append(
            {
                "ruleId": finding.rule_id,
                "level": {"error": "error", "warning": "warning", "info": "note"}[finding.severity],
                "message": {"text": finding.message},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": finding.file},
                            "region": {"startLine": max(1, finding.line), "startColumn": max(1, finding.column)},
                        }
                    }
                ],
                "properties": {"suggestion": finding.suggestion, "penalty": finding.penalty},
                "helpUri": "https://github.com/youbilin/postgres-doctor#rules",
                "shortDescription": {"text": meta.title if meta else finding.rule_id},
            }
        )
    payload = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "postgres-doctor",
                        "version": tool_version,
                        "informationUri": "https://github.com/youbilin/postgres-doctor",
                        "rules": [
                            {
                                "id": meta.id,
                                "name": meta.title,
                                "shortDescription": {"text": meta.summary},
                                "fullDescription": {"text": meta.summary},
                                "help": {"text": meta.fix},
                                "properties": {"category": meta.category, "severity": meta.severity},
                            }
                            for meta in RULE_METAS.values()
                        ],
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def render_github_annotations(report: DiagnosisReport) -> str:
    """``::error file=...,line=...::msg`` workflow commands."""
    lines: list[str] = []
    for finding in report.findings:
        command = {"error": "error", "warning": "warning", "info": "notice"}[finding.severity]
        message = f"[{finding.rule_id}] {finding.message} Fix: {finding.suggestion}".replace("\n", " ")
        lines.append(
            f"::{command} file={finding.file},line={finding.line},col={finding.column},title={finding.rule_id}::{message}"
        )
    return "\n".join(lines)


def render_markdown(report: DiagnosisReport, title: str = "Postgres Doctor") -> str:
    """PR comment body with the score badge and a compact findings table."""
    status = "PASS" if report.passed else "FAIL"
    badge = f"![score](https://img.shields.io/badge/postgres_health-{report.score}%2F100-{'brightgreen' if report.passed else 'red'})"
    out: list[str] = [f"## {title}: {report.score}/100 ({report.grade}) — **{status}**", "", badge, ""]
    out.append(
        f"Scanned **{report.scanned_files}** SQL file(s) · "
        f"**{report.error_count}** error(s) · **{report.warning_count}** warning(s) · "
        f"threshold **{report.min_score}**"
    )
    out.append("")

    if not report.findings:
        out.append("No findings. Ship it. ✅")
        return "\n".join(out)

    out.append("| Rule | Severity | Location | Finding | Fix |")
    out.append("| --- | --- | --- | --- | --- |")
    for finding in report.findings[:50]:
        location = f"`{finding.file}:{finding.line}`"
        message = finding.message.replace("|", "\\|")
        fix = finding.suggestion.replace("|", "\\|")
        out.append(f"| `{finding.rule_id}` | {finding.severity} | {location} | {message} | {fix} |")
    if len(report.findings) > 50:
        out.append("")
        out.append(f"_… and {len(report.findings) - 50} more finding(s)._")
    out.append("")
    out.append("<sub>Deterministic, offline static analysis by postgres-doctor.</sub>")
    return "\n".join(out)


def _score_bar(score: int, width: int = 20) -> str:
    filled = int(round(width * score / 100))
    return "#" * filled + "-" * (width - filled)


def render_text(report: DiagnosisReport, color: bool = False, show_files: bool = True) -> str:
    """Human terminal output with a deterministic header and per-finding detail."""
    lines: list[str] = []
    header = "Postgres Doctor"
    status = "PASS" if report.passed else "FAIL"
    status_color = "green" if report.passed else "red"
    grade = report.grade

    lines.append(_paint(f"{header}  v0.2.0", "bold", color))
    badge = _GRADE_BADGE.get(grade, grade) if color else f"[{grade}]"
    lines.append(
        f"  Health Score: {_paint(str(report.score), status_color, color)}/100 "
        f"{badge} {_paint(status, status_color, color)}  [{_score_bar(report.score)}]"
    )
    parts = [
        f"{report.scanned_files} file(s)",
        f"{report.error_count} error(s)",
        f"{report.warning_count} warning(s)",
        f"{report.info_count} info",
        f"threshold {report.min_score}",
    ]
    lines.append("  " + " · ".join(parts))
    if report.scanned_paths:
        lines.append(_paint("  scanned: " + ", ".join(report.scanned_paths), "dim", color))
    if report.runner:
        lines.append(
            _paint(
                f"  runner:  {report.runner} (transactions: {report.transaction_mode})",
                "dim",
                color,
            )
        )

    if not report.findings:
        lines.append("")
        lines.append(_paint("  No findings. Your migrations are safe to ship.", "green", color))
        return "\n".join(lines)

    if show_files and report.files:
        lines.append("")
        lines.append(_paint("  Files", "bold", color))
        for file_report in report.files:
            marker = _paint(f"{file_report.score:>3}", "green" if file_report.score >= 80 else "red", color)
            counts = f"{file_report.errors}E {file_report.warnings}W"
            lines.append(f"    {marker}  {file_report.file}  {_paint(counts, 'dim', color)}")

    grouped: dict[str, list[Finding]] = {}
    for finding in report.findings:
        grouped.setdefault(finding.rule_id, []).append(finding)

    lines.append("")
    lines.append(_paint("  Findings", "bold", color))
    for rule_id, items in grouped.items():
        severity = items[0].severity
        title = items[0].title or rule_id
        lines.append("")
        lines.append(
            f"  {_paint(severity.upper(), _SEVERITY_COLOR[severity], color)} "
            f"{_paint(rule_id, 'magenta', color)} {title} ({len(items)})"
        )
        for finding in items:
            lines.append(f"    {finding.file}:{finding.line}:{finding.column}")
            lines.append(f"      {finding.message}")
            if finding.snippet:
                lines.append(_paint(f"      > {finding.snippet}", "dim", color))
            lines.append(_paint(f"      Fix: {finding.suggestion}", "green", color))

    return "\n".join(lines)


def summary_line(report: DiagnosisReport) -> str:
    """Single line summary used by CI logs and the pre-commit hook."""
    status = "PASS" if report.passed else "FAIL"
    return (
        f"postgres-doctor: {report.score}/100 ({report.grade}) {status} — "
        f"{report.error_count} errors, {report.warning_count} warnings in {report.scanned_files} file(s)"
    )


def severity_counts(report: DiagnosisReport) -> dict[str, int]:
    return dict(Counter(item.severity for item in report.findings))
