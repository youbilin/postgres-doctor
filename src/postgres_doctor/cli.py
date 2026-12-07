"""Command-line interface for postgres-doctor."""

import argparse
import json
import sys
from collections.abc import Sequence

from postgres_doctor.scanner import scan_path

VERSION = "0.1.0-scaffold"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="postgres-doctor",
        description="Deterministic PostgreSQL migration & SQL health checker CLI.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")

    subparsers = parser.add_subparsers(dest="command")
    scan_parser = subparsers.add_parser("scan", help="Scan SQL files or migration directories.")
    scan_parser.add_argument("path", nargs="?", default=".", help="SQL file or directory to scan.")
    scan_parser.add_argument("--format", choices=("text", "json"), default="text")
    scan_parser.add_argument("--min-score", type=int, default=80)
    scan_parser.add_argument("--diff", action="store_true", help="[P1 stub] Scan git diff files only.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command != "scan":
        parser.print_help()
        return 0

    if args.diff:
        print("[stub] --diff incremental PR gate is planned for P1; running full path scan.", file=sys.stderr)

    report = scan_path(args.path, min_score=args.min_score)

    if args.format == "json":
        print(json.dumps(report.to_dict(), indent=2))
    else:
        status = "PASS" if report.passed else "FAIL"
        print(f"Postgres Doctor Health Score: {report.score}/100 [{status}] ({report.scanned_files} file(s) scanned)")
        for item in report.findings:
            print(f"  - [{item.severity.upper()}] {item.rule_id} {item.file}:{item.line} - {item.message}")
            print(f"    Fix: {item.suggestion}")

    return 0 if report.passed else 1
