"""Row-Level Security (RLS) and multi-tenant safety rules (PG201)."""

import re

from postgres_doctor.models import Finding

_TENANT_TABLE_RE = re.compile(
    r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:\"?[a-zA-Z0-9_]+\"?\.)?\"?(users|tenants|accounts|orders|invoices)\b",
    re.IGNORECASE,
)


def check_rls_security(file_path: str, content: str) -> list[Finding]:
    """Flag multi-tenant/sensitive tables created without Row-Level Security enabled."""
    findings: list[Finding] = []
    has_rls = "ENABLE ROW LEVEL SECURITY" in content.upper()

    if not has_rls:
        for idx, line in enumerate(content.splitlines(), start=1):
            match = _TENANT_TABLE_RE.search(line)
            if match:
                findings.append(
                    Finding(
                        rule_id="PG201",
                        severity="warning",
                        file=file_path,
                        line=idx,
                        message=f"Sensitive table '{match.group(1)}' created without ENABLE ROW LEVEL SECURITY.",
                        suggestion="Add ALTER TABLE ... ENABLE ROW LEVEL SECURITY and explicit policies.",
                        penalty=15,
                    )
                )

    # TODO(P0): Verify CREATE POLICY completeness and scan Python/TS ORM raw SQL string interpolation.
    return findings
