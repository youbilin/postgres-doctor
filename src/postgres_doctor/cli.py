"""Command-line interface for postgres-doctor."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from postgres_doctor.config import Config, ConfigError, load_config
from postgres_doctor.discovery import detect_orms, discover_sql_files
from postgres_doctor.gitdiff import GitError, changed_sql_under, is_git_repo
from postgres_doctor.models import DiagnosisReport
from postgres_doctor.report import (
    render_github_annotations,
    render_json,
    render_markdown,
    render_sarif,
    render_text,
    summary_line,
)
from postgres_doctor.rules import RULE_METAS, RULE_IDS
from postgres_doctor.scanner import scan_files

VERSION = "0.2.0"
EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2

FORMATS = ("text", "json", "markdown", "sarif", "github")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="postgres-doctor",
        description=(
            "Deterministic, offline PostgreSQL migration and SQL health doctor. "
            "Scores 0-100, fails CI below --min-score, and never connects to a database."
        ),
        epilog="Docs: https://github.com/youbilin/postgres-doctor",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")

    subparsers = parser.add_subparsers(dest="command")

    scan = subparsers.add_parser("scan", help="Scan SQL files or migration directories.")
    _add_scan_options(scan)

    rules = subparsers.add_parser("rules", help="List every rule with severity and penalty.")
    rules.add_argument("--format", choices=("text", "json"), default="text")
    rules.add_argument("--category", choices=("lock", "query", "security"), default=None)

    explain = subparsers.add_parser("explain", help="Show the full description of one rule.")
    explain.add_argument("rule_id", help="Rule id such as PG001")

    trace = subparsers.add_parser(
        "explain-finding",
        help="Trace one finding: the covering statement plus the token stream that triggered it.",
    )
    trace.add_argument("location", help="FILE:LINE[:RULE], for example migrations/001.sql:12:PG001")

    init = subparsers.add_parser("init", help="Write a starter .pgdoctor.toml.")
    init.add_argument("--force", action="store_true", help="Overwrite an existing config file.")

    subparsers.add_parser("version", help="Print the version.")

    return parser


def _add_scan_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path", nargs="?", default=".", help="SQL file or directory to scan (default: .).")
    parser.add_argument("--format", choices=FORMATS, default=None, help="Output format.")
    parser.add_argument("--min-score", type=int, default=None, help="Fail below this 0-100 score (default: 80).")
    parser.add_argument(
        "--diff",
        nargs="?",
        const="",
        default=None,
        metavar="BASE",
        help="Only score SQL files changed since BASE (default: config diff_base, usually origin/main).",
    )
    parser.add_argument("--target-version", type=int, default=None, help="Target PostgreSQL major version (11-18).")
    parser.add_argument("--config", default=None, help="Path to an explicit .pgdoctor.toml.")
    parser.add_argument("--ignore", action="append", default=[], metavar="RULE", help="Ignore a rule id (repeatable).")
    parser.add_argument("--only", action="append", default=[], metavar="RULE", help="Run only these rule ids.")
    parser.add_argument("--fail-on-warning", action="store_true", help="Treat warnings as failures.")
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI colors in text output.")
    parser.add_argument("--quiet", "-q", action="store_true", help="Print only the summary line.")
    parser.add_argument("--output", "-o", default=None, help="Write the rendered report to a file.")
    parser.add_argument("--list-orm", action="store_true", help="Print detected ORM/migration layouts and exit.")


def _build_config(args: argparse.Namespace, target: Path) -> Config:
    try:
        config = load_config(args.config, start=target if target.exists() else Path.cwd())
    except ConfigError as exc:
        print(f"postgres-doctor: {exc}", file=sys.stderr)
        raise SystemExit(EXIT_USAGE) from exc

    if args.min_score is not None:
        if not 0 <= args.min_score <= 100:
            print("postgres-doctor: --min-score must be between 0 and 100", file=sys.stderr)
            raise SystemExit(EXIT_USAGE)
        config.min_score = args.min_score
    if args.target_version is not None:
        config.target_version = args.target_version
    if args.format is not None:
        config.format = args.format
    if args.fail_on_warning:
        config.fail_on_warning = True
    if args.ignore:
        config.ignore_rules = list(dict.fromkeys([*config.ignore_rules, *args.ignore]))
    if args.only:
        config.only_rules = list(dict.fromkeys([*config.only_rules, *args.only]))
    return config


def _run_scan(args: argparse.Namespace) -> int:
    target = Path(args.path)
    if not target.exists():
        print(f"postgres-doctor: path not found: {target}", file=sys.stderr)
        return EXIT_USAGE

    config = _build_config(args, target)

    if args.list_orm:
        base = target if target.is_dir() else target.parent
        detected = detect_orms(base)
        print("\n".join(detected) if detected else "no ORM migration layout detected")
        return EXIT_OK

    diff_base: str | None = None
    if args.diff is not None:
        diff_base = args.diff or config.diff_base

    if diff_base is not None:
        return _run_diff_scan(target, config, diff_base, args)

    discovered, skipped = discover_sql_files(
        target,
        include=config.include,
        exclude=config.exclude,
        ignore_paths=config.ignore_paths,
        root=target if target.is_dir() else target.parent,
    )
    report = scan_files(
        [(item.display, item.path) for item in discovered],
        config=config,
        skipped=skipped,
        scanned_paths=[str(target)],
    )
    return _emit(report, config, args)


def _run_diff_scan(target: Path, config: Config, diff_base: str, args: argparse.Namespace) -> int:
    probe = target if target.is_dir() else target.parent
    if not is_git_repo(probe):
        print(
            f"postgres-doctor: --diff requires a git repository (checked {probe}); falling back to a full scan.",
            file=sys.stderr,
        )
        discovered, skipped = discover_sql_files(
            target,
            include=config.include,
            exclude=config.exclude,
            ignore_paths=config.ignore_paths,
            root=probe,
        )
        report = scan_files(
            [(item.display, item.path) for item in discovered], config=config, skipped=skipped
        )
        return _emit(report, config, args)

    try:
        changed = changed_sql_under(target if target.is_dir() else target, diff_base, cwd=probe)
    except GitError as exc:
        print(f"postgres-doctor: cannot compute git diff: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if not changed:
        print(
            f"postgres-doctor: no changed SQL files since {diff_base}; nothing to gate.",
            file=sys.stderr,
        )
        report = DiagnosisReport(scanned_files=0, score=100, passed=True, min_score=config.min_score)
        return _emit(report, config, args)

    base = probe.resolve()
    pairs: list[tuple[str, Path]] = []
    for file_path in changed:
        try:
            display = file_path.resolve().relative_to(base).as_posix()
        except ValueError:
            display = file_path.as_posix()
        pairs.append((display, file_path))

    report = scan_files(pairs, config=config, scanned_paths=[str(target)])
    return _emit(report, config, args)


def _emit(report: DiagnosisReport, config: Config, args: argparse.Namespace) -> int:
    fmt = config.format if config.format in FORMATS else "text"

    if fmt == "json":
        output = render_json(report)
    elif fmt == "markdown":
        output = render_markdown(report)
    elif fmt == "sarif":
        output = render_sarif(report, VERSION)
    elif fmt == "github":
        output = "\n".join(filter(None, [summary_line(report), render_github_annotations(report)]))
    else:
        color = not args.no_color and _supports_color()
        output = render_text(report, color=color)

    if args.output:
        # --quiet is a stdout concern only: the file must always contain the
        # requested format, otherwise `--format json --output x.json -q` writes a
        # one-line summary into a .json path and every consumer breaks.
        Path(args.output).write_text(output + "\n", encoding="utf-8")
        print(summary_line(report))
    elif args.quiet:
        print(summary_line(report))
    else:
        print(output)

    return EXIT_OK if report.passed else EXIT_FINDINGS


def _supports_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return sys.stdout.isatty()


def _run_rules(args: argparse.Namespace) -> int:
    metas = [meta for meta in RULE_METAS.values() if args.category is None or meta.category == args.category]
    metas.sort(key=lambda item: item.id)
    if args.format == "json":
        import json

        print(
            json.dumps(
                [
                    {
                        "id": meta.id,
                        "title": meta.title,
                        "severity": meta.severity,
                        "penalty": meta.penalty,
                        "category": meta.category,
                        "summary": meta.summary,
                        "fix": meta.fix,
                    }
                    for meta in metas
                ],
                indent=2,
                ensure_ascii=False,
            )
        )
        return EXIT_OK

    print(f"postgres-doctor {VERSION} — {len(metas)} rule(s)\n")
    width = max(len(meta.id) for meta in metas) if metas else 6
    for meta in metas:
        print(f"  {meta.id:<{width}}  {meta.severity:<7} -{meta.penalty:<3} [{meta.category}] {meta.title}")
    return EXIT_OK


def _run_explain(args: argparse.Namespace) -> int:
    meta = RULE_METAS.get(args.rule_id.upper())
    if meta is None:
        print(f"postgres-doctor: unknown rule '{args.rule_id}'. Known ids: {', '.join(RULE_IDS)}", file=sys.stderr)
        return EXIT_USAGE
    print(f"{meta.id} — {meta.title}")
    print(f"  severity: {meta.severity}")
    print(f"  penalty:  -{meta.penalty} (capped at -{meta.effective_cap} per file)")
    print(f"  category: {meta.category}")
    print()
    print(f"  Why:  {meta.summary}")
    print(f"  Fix:  {meta.fix}")
    return EXIT_OK


def _run_trace(args: argparse.Namespace) -> int:
    from postgres_doctor.trace import main as trace_main

    return trace_main([args.location])


CONFIG_TEMPLATE = """# .pgdoctor.toml — postgres-doctor configuration
# Docs: https://github.com/youbilin/postgres-doctor

[tool.pgdoctor]
# Fail the run (exit code 1) when the health score drops below this value.
min_score = 80

# Target PostgreSQL major version; changes which findings are real.
target_version = 16

# Base branch used by `postgres-doctor scan . --diff`.
diff_base = "origin/main"

# Treat warnings as failures (recommended for release branches).
fail_on_warning = false

# Rules to silence, e.g. ["PG101", "PG104"].
ignore_rules = []

# Only run these rules (empty = all).
only_rules = []

# Paths (glob) that never get scanned.
ignore_paths = ["**/generated/**", "**/vendor/**"]
exclude = []
include = ["**/*.sql"]
"""


def _run_init(args: argparse.Namespace) -> int:
    target = Path(".pgdoctor.toml")
    if target.exists() and not args.force:
        print(f"postgres-doctor: {target} already exists (use --force to overwrite)", file=sys.stderr)
        return EXIT_USAGE
    target.write_text(CONFIG_TEMPLATE, encoding="utf-8")
    print(f"postgres-doctor: wrote {target}")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command is None:
        parser.print_help()
        return EXIT_OK
    if args.command == "version":
        print(VERSION)
        return EXIT_OK
    if args.command == "scan":
        try:
            return _run_scan(args)
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "rules":
        return _run_rules(args)
    if args.command == "explain":
        return _run_explain(args)
    if args.command == "explain-finding":
        return _run_trace(args)
    if args.command == "init":
        return _run_init(args)
    parser.print_help()
    return EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
