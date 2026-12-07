"""Explain a single finding: which tokens produced it, and why.

``postgres-doctor explain-finding <file>:<line>[:<rule>]`` re-runs the analysis on
the statement covering that line and prints the token stream, the matched rule
and the suggested fix. This is the false-positive triage path: a user can see
exactly which token the rule anchored on instead of filing a blind bug report.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from postgres_doctor.config import Config
from postgres_doctor.models import Finding
from postgres_doctor.rules import RULE_METAS
from postgres_doctor.scanner import analyze_text
from postgres_doctor.sql.statements import Statement, split_statements


@dataclass
class Trace:
    file: str
    line: int
    statements: list[Statement]
    findings: list[Finding]
    token_rows: list[tuple[int, str, str, int]]


def parse_location(spec: str) -> tuple[Path, int, str | None]:
    """Parse ``PATH:LINE[:RULE]``.

    The path is parsed from the left so a Windows drive letter (``D:/x.sql``) and
    a UNC-ish path survive; only the last one or two segments are interpreted.
    """
    rule: str | None = None
    head = spec
    tail = spec.rsplit(":", 1)[-1]
    if tail.upper().startswith("PG") and tail[2:].isdigit():
        rule = tail.upper()
        head = spec[: -(len(tail) + 1)]

    path_part, sep, line_part = head.rpartition(":")
    if not sep or not path_part:
        raise ValueError("expected PATH:LINE[:RULE]")
    try:
        line = int(line_part)
    except ValueError as exc:
        raise ValueError(f"'{line_part}' is not a line number") from exc
    if line < 1:
        raise ValueError("line must be >= 1")
    return Path(path_part), line, rule


def trace_finding(path: Path, line: int, rule: str | None, config: Config) -> Trace:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    statements = split_statements(text)
    covering = [item for item in statements if item.line <= line <= item.end_line]
    findings = analyze_text(str(path), text, config=config)
    matched = [
        item
        for item in findings
        if item.line == line and (rule is None or item.rule_id == rule)
    ]
    if not matched and rule is not None:
        matched = [item for item in findings if item.rule_id == rule]

    token_rows: list[tuple[int, str, str, int]] = []
    for statement in covering:
        for token in statement.tokens:
            token_rows.append((token.line, token.kind, token.text, token.column))
    return Trace(file=str(path), line=line, statements=covering, findings=matched, token_rows=token_rows)


def render_trace(trace: Trace) -> str:
    out: list[str] = [f"Trace for {trace.file}:{trace.line}", ""]
    if not trace.statements:
        out.append("  No statement covers that line (blank line, comment, or out of range).")
    for statement in trace.statements:
        out.append(f"  Statement #{statement.index} (lines {statement.line}-{statement.end_line})")
        if statement.in_transaction:
            out.append("    in_transaction: True (PG003 can fire here)")
        out.append("")
        out.append("    line:col  kind     token")
        for token_line, kind, text, column in trace.token_rows:
            marker = ">>" if token_line == trace.line else "  "
            out.append(f"  {marker}{token_line}:{column:<5} {kind:<8} {text[:70]}")
        out.append("")

    if not trace.findings:
        out.append("  No finding matched. The line may be a comment, a string literal, or already fixed.")
        out.append("  If a rule fired elsewhere in the file, run without :RULE to see everything near that line.")
        return "\n".join(out)

    out.append("  Findings on this line")
    for finding in trace.findings:
        meta = RULE_METAS.get(finding.rule_id)
        out.append("")
        out.append(f"    {finding.rule_id} — {finding.title or (meta.title if meta else '')}")
        out.append(f"      severity: {finding.severity}   penalty: -{finding.penalty}")
        out.append(f"      at:       {finding.file}:{finding.line}:{finding.column}")
        out.append(f"      message:  {finding.message}")
        out.append(f"      fix:      {finding.suggestion}")
        if meta:
            out.append(f"      rationale: {meta.summary}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: postgres-doctor explain-finding PATH:LINE[:RULE]", file=sys.stderr)
        return 2
    try:
        path, line, rule = parse_location(argv[0])
    except ValueError as exc:
        print(f"postgres-doctor: {exc}", file=sys.stderr)
        return 2
    if not path.is_file():
        print(f"postgres-doctor: file not found: {path}", file=sys.stderr)
        return 2
    config = Config()
    trace = trace_finding(path, line, rule, config)
    print(render_trace(trace))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
