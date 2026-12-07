"""Index and query hygiene rules (PG101)."""

import re

from postgres_doctor.models import Finding

_SELECT_STAR_RE = re.compile(r"\bSELECT\s+\*\s+FROM\b", re.IGNORECASE)


def check_index_hygiene(file_path: str, content: str) -> list[Finding]:
    """Detect query anti-patterns and missing index hints."""
    findings: list[Finding] = []
    for idx, line in enumerate(content.splitlines(), start=1):
        if _SELECT_STAR_RE.search(line):
            findings.append(
                Finding(
                    rule_id="PG101",
                    severity="warning",
                    file=file_path,
                    line=idx,
                    message="Avoid SELECT * in production queries; it breaks covering indexes and bloats I/O.",
                    suggestion="Explicitly list required columns.",
                    penalty=10,
                )
            )

    # TODO(P0): Add unindexed foreign key checks, composite index column ordering, and ORM N+1 static rules.
    return findings
