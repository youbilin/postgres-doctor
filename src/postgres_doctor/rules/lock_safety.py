"""Lock-safety migration rules (PG001, PG002)."""

import re

from postgres_doctor.models import Finding

_CREATE_INDEX_RE = re.compile(r"\bCREATE\s+(?:UNIQUE\s+)?INDEX\b(?!\s+CONCURRENTLY\b)", re.IGNORECASE)
_ADD_NOT_NULL_RE = re.compile(
    r"\bALTER\s+TABLE\b[\s\S]*?\bADD\s+COLUMN\b[\s\S]*?\bNOT\s+NULL\b",
    re.IGNORECASE,
)


def check_lock_safety(file_path: str, content: str) -> list[Finding]:
    """Detect PostgreSQL DDL operations that acquire dangerous table locks."""
    findings: list[Finding] = []
    lines = content.splitlines()

    for idx, line in enumerate(lines, start=1):
        if _CREATE_INDEX_RE.search(line):
            findings.append(
                Finding(
                    rule_id="PG001",
                    severity="error",
                    file=file_path,
                    line=idx,
                    message="CREATE INDEX without CONCURRENTLY blocks writes on the target table.",
                    suggestion="Use CREATE INDEX CONCURRENTLY outside a transaction block.",
                    penalty=20,
                )
            )

        if _ADD_NOT_NULL_RE.search(line) and "DEFAULT" not in line.upper():
            findings.append(
                Finding(
                    rule_id="PG002",
                    severity="error",
                    file=file_path,
                    line=idx,
                    message="Adding a NOT NULL column without a DEFAULT fails on non-empty tables or locks writes.",
                    suggestion="Add the column nullable, backfill in batches, then validate a CHECK constraint.",
                    penalty=20,
                )
            )

    # TODO(P0): Replace line regexes with pglast/sqlglot AST traversal and lock_timeout checks.
    return findings
