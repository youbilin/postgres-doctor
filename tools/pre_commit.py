#!/usr/bin/env python3
"""Pre-commit guard: block a commit whose migrations would break production.

Install with:

    ln -sf ../../tools/pre_commit.py .git/hooks/pre-commit   # POSIX
    copy /Y tools\\pre_commit.py .git\\hooks\\pre-commit.bat    # Windows (see below)

It scans only the SQL files staged for this commit (``git diff --cached``) and
fails on *errors* while letting *warnings* through, so it never stalls work on a
style nit but always stops a lock-table migration.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from postgres_doctor.config import load_config  # noqa: E402
from postgres_doctor.models import Finding  # noqa: E402
from postgres_doctor.scanner import analyze_text  # noqa: E402

SENSITIVE_THRESHOLD = 0


def staged_sql_files() -> list[Path]:
    try:
        completed = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMRT"],
            capture_output=True,
            text=True,
            check=False,
            cwd=str(ROOT),
        )
    except OSError:
        return []
    if completed.returncode != 0:
        return []
    files = []
    for line in completed.stdout.splitlines():
        if line.endswith(".sql"):
            candidate = ROOT / line
            if candidate.is_file():
                files.append(candidate)
    return files


def main() -> int:
    files = staged_sql_files()
    if not files:
        return 0

    config = load_config(start=ROOT)
    blocking: list[Finding] = []
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        for finding in analyze_text(str(path.relative_to(ROOT)), text, config=config):
            if finding.severity == "error":
                blocking.append(finding)

    if not blocking:
        print(f"postgres-doctor: {len(files)} staged SQL file(s) look safe.", file=sys.stderr)
        return 0

    print("postgres-doctor blocked this commit:", file=sys.stderr)
    for finding in blocking:
        print(f"  {finding.rule_id} {finding.file}:{finding.line} — {finding.message}", file=sys.stderr)
        print(f"    fix: {finding.suggestion}", file=sys.stderr)
    print(
        "\nFix the statements above, or commit with --no-verify if this is intentional.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
