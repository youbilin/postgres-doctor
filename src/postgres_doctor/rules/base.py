"""Rule definition primitives shared by every checker."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Protocol

from postgres_doctor.config import Config
from postgres_doctor.models import Finding, Severity
from postgres_doctor.sql.lexer import Token
from postgres_doctor.sql.statements import Statement, split_statements, find_sequence
from postgres_doctor.sql.lexer import tokenize


@dataclass(frozen=True)
class RuleMeta:
    """Immutable rule metadata surfaced in reports and documentation."""

    id: str
    title: str
    severity: Severity
    penalty: int
    category: str
    summary: str
    fix: str
    since_version: int = 0
    max_penalty: int | None = None

    @property
    def effective_cap(self) -> int:
        return self.max_penalty if self.max_penalty is not None else self.penalty * 2


@dataclass
class FileContext:
    """Everything a rule needs about one SQL file, parsed once."""

    path: str
    text: str
    config: Config
    tokens: list[Token] = field(default_factory=list)
    _statements: list[Statement] | None = None
    _lines: list[str] | None = None

    def __post_init__(self) -> None:
        if not self.tokens:
            self.tokens = tokenize(self.text)

    @property
    def statements(self) -> list[Statement]:
        if self._statements is None:
            self._statements = split_statements(self.text, self.tokens)
        return self._statements

    @property
    def lines(self) -> list[str]:
        if self._lines is None:
            self._lines = self.text.splitlines()
        return self._lines

    def line_text(self, line: int) -> str:
        if 1 <= line <= len(self.lines):
            return self.lines[line - 1].strip()
        return ""

    def has_sequence(self, *words: str) -> bool:
        return find_sequence(self.tokens, words) != -1

    def finding(
        self,
        meta: RuleMeta,
        message: str,
        line: int,
        column: int = 1,
        suggestion: str | None = None,
        severity: Severity | None = None,
        penalty: int | None = None,
    ) -> Finding:
        return Finding(
            rule_id=meta.id,
            severity=severity or meta.severity,
            file=self.path,
            line=line,
            column=column,
            message=message,
            suggestion=suggestion if suggestion is not None else meta.fix,
            penalty=meta.penalty if penalty is None else penalty,
            title=meta.title,
            snippet=self.line_text(line),
        )


class Rule(Protocol):
    """A deterministic checker over a single parsed SQL file."""

    meta: RuleMeta

    def check(self, ctx: FileContext) -> Iterator[Finding]: ...


@dataclass(frozen=True)
class FunctionRule:
    """Convenience wrapper binding metadata to a check function."""

    meta: RuleMeta
    func: object

    def check(self, ctx: FileContext) -> Iterator[Finding]:
        return self.func(ctx)  # type: ignore[misc]
