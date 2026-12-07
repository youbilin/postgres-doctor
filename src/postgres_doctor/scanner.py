"""Scan orchestration: discovery, rule execution and report assembly."""

from __future__ import annotations

from pathlib import Path

from postgres_doctor.config import Config, load_config
from postgres_doctor.discovery import discover_sql_files
from postgres_doctor.models import DiagnosisReport, Finding
from postgres_doctor.rules import ALL_RULES, RULE_METAS
from postgres_doctor.rules.base import FileContext
from postgres_doctor.runners import detect_runner
from postgres_doctor.scoring import build_report


def analyze_text(
    file_label: str,
    sql_text: str,
    *,
    config: Config | None = None,
) -> list[Finding]:
    """Run every enabled rule over an in-memory SQL document."""
    config = config or Config()
    ctx = FileContext(path=file_label, text=sql_text, config=config)
    findings: list[Finding] = []
    for rule in ALL_RULES:
        for finding in rule.check(ctx):
            if config.is_rule_enabled(finding.rule_id):
                findings.append(finding)
    return sorted(findings, key=lambda item: item.sort_key())


def scan_sql_text(
    file_label: str,
    sql_text: str,
    min_score: int = 80,
    *,
    config: Config | None = None,
) -> DiagnosisReport:
    """Run all rules against an in-memory SQL string."""
    config = config or Config(min_score=min_score)
    findings = analyze_text(file_label, sql_text, config=config)
    return build_report(
        {file_label: findings},
        min_score=min_score,
        metas=RULE_METAS,
        fail_on_warning=config.fail_on_warning,
        scanned_paths=[file_label],
    )


def scan_files(
    files: list[tuple[str, Path]],
    *,
    config: Config,
    skipped: list[str] | None = None,
    scanned_paths: list[str] | None = None,
    runner: str | None = None,
) -> DiagnosisReport:
    """Scan an explicit ``(display, path)`` list."""
    per_file: dict[str, list[Finding]] = {}
    unreadable: list[str] = list(skipped or [])

    for display, file_path in files:
        try:
            text = file_path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            unreadable.append(display)
            continue
        per_file[display] = analyze_text(display, text, config=config)

    report = build_report(
        per_file,
        min_score=config.min_score,
        metas=RULE_METAS,
        fail_on_warning=config.fail_on_warning,
        skipped_files=unreadable,
        scanned_paths=scanned_paths or [str(item[1]) for item in files],
    )
    report.runner = runner if runner is not None else config.runner
    report.transaction_mode = config.transaction_mode
    return report


def scan_path(
    path: str | Path,
    min_score: int | None = None,
    *,
    config: Config | None = None,
) -> DiagnosisReport:
    """Scan a SQL file or directory tree and produce a 0-100 DiagnosisReport."""
    target = Path(path)
    config = config or load_config(start=target if target.exists() else Path.cwd())
    if min_score is not None:
        config = Config(**{**config.to_dict(), "min_score": min_score})

    runner = detect_runner(target if target.is_dir() else target.parent)
    config.transaction_mode = runner.mode
    config.runner = runner.runner

    discovered, skipped = discover_sql_files(
        target,
        include=config.include,
        exclude=config.exclude,
        ignore_paths=config.ignore_paths,
        root=target if target.is_dir() else target.parent,
    )
    return scan_files(
        [(item.display, item.path) for item in discovered],
        config=config,
        skipped=skipped,
        scanned_paths=[str(target)],
        runner=runner.runner,
    )
