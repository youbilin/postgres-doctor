"""Token level helpers shared by every rule."""

from __future__ import annotations

from dataclasses import dataclass

from postgres_doctor.sql.lexer import NUMBER, OP, PARAM, PUNCT, QIDENT, STRING, WORD, Token
from postgres_doctor.sql.statements import Statement

_RESERVED_NAME_STOP = frozenset(
    {
        "ON",
        "USING",
        "WHERE",
        "SET",
        "AS",
        "WITH",
        "INCLUDE",
        "TABLESPACE",
        "WHERE",
        "NULLS",
        "DEFAULT",
    }
)

INDEX_MODIFIERS = frozenset({"ASC", "DESC", "NULLS", "FIRST", "LAST", "COLLATE", "USING"})

KEYWORD_AFTER_COMMA = frozenset(
    {
        "PRIMARY",
        "UNIQUE",
        "CONSTRAINT",
        "FOREIGN",
        "CHECK",
        "EXCLUDE",
        "LIKE",
        "INHERITS",
        "PARTITION",
    }
)


def unquote(name: str) -> str:
    """Normalise a possibly quoted identifier to a comparable lower case name."""
    if name.startswith('"') and name.endswith('"') and len(name) >= 2:
        return name[1:-1].replace('""', '"')
    return name.lower()


def is_punct(token: Token, char: str) -> bool:
    return token.kind == PUNCT and token.text == char


def is_word(token: Token, *words: str) -> bool:
    return token.kind == WORD and token.text.upper() in words


@dataclass(frozen=True, slots=True)
class QualifiedName:
    parts: tuple[str, ...]
    start: int
    end: int

    @property
    def display(self) -> str:
        return ".".join(self.parts)

    @property
    def basename(self) -> str:
        return self.parts[-1] if self.parts else ""


def read_qualified_name(tokens: list[Token], start: int) -> QualifiedName | None:
    """Read ``schema.table`` / ``"Quoted"."Table"`` starting at *start*."""
    parts: list[str] = []
    index = start
    while index < len(tokens):
        token = tokens[index]
        if token.kind in (WORD, QIDENT):
            name = unquote(token.text)
            if not parts and token.kind == WORD and token.text.upper() in _RESERVED_NAME_STOP:
                return None
            parts.append(name)
            index += 1
            if index < len(tokens) and is_punct(tokens[index], "."):
                index += 1
                continue
            break
        return None
    if not parts:
        return None
    return QualifiedName(tuple(parts), start, index)


def skip_parenthesised(tokens: list[Token], start: int) -> int:
    """Given the index of ``(``, return the index just after the matching ``)``."""
    if start >= len(tokens) or not is_punct(tokens[start], "("):
        return start
    depth = 0
    index = start
    while index < len(tokens):
        token = tokens[index]
        if is_punct(token, "("):
            depth += 1
        elif is_punct(token, ")"):
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return index


def find_word(tokens: list[Token], word: str, start: int = 0, stop_at: set[str] | None = None) -> int:
    """Return the index of the next bare *word* token, or -1."""
    wanted = word.upper()
    for index in range(start, len(tokens)):
        token = tokens[index]
        if token.kind == WORD:
            if token.text.upper() == wanted:
                return index
            if stop_at and token.text.upper() in stop_at:
                return -1
    return -1


def find_punct(tokens: list[Token], char: str, start: int = 0, stop_at_word: set[str] | None = None) -> int:
    for index in range(start, len(tokens)):
        token = tokens[index]
        if is_punct(token, char):
            return index
        if stop_at_word and token.kind == WORD and token.text.upper() in stop_at_word:
            return -1
    return -1


def index_depth(tokens: list[Token]) -> list[int]:
    """Paren depth before each token (useful for statement level scans)."""
    depths: list[int] = []
    depth = 0
    for token in tokens:
        depths.append(depth)
        if is_punct(token, "("):
            depth += 1
        elif is_punct(token, ")"):
            depth = max(0, depth - 1)
    return depths


def column_list(tokens: list[Token], start: int) -> tuple[list[str], int, bool]:
    """Parse a ``(a, b int, lower(c))`` style list starting at *start*.

    Returns the leading identifier of each comma separated group, the index after
    the closing paren and whether any group started with an expression.
    """
    if start >= len(tokens) or not is_punct(tokens[start], "("):
        return [], start, False
    end = skip_parenthesised(tokens, start)
    inner = tokens[start + 1 : end - 1]
    columns: list[str] = []
    expression = False
    expecting_name = True

    for token in inner:
        if is_punct(token, ","):
            expecting_name = True
            continue
        if is_punct(token, "("):
            if expecting_name:
                expression = True
                expecting_name = False
            continue
        if token.kind == OP:
            continue
        if not expecting_name:
            continue
        if token.kind in (WORD, QIDENT):
            name = unquote(token.text)
            if token.kind == WORD and name.upper() in KEYWORD_AFTER_COMMA:
                expecting_name = False
                continue
            columns.append(name)
            expecting_name = False
        else:
            expression = True
            expecting_name = False
    return columns, end, expression


def table_reference(statement: Statement, keyword: str = "TABLE") -> QualifiedName | None:
    """Read the target relation after a leading DDL keyword such as TABLE/INDEX."""
    tokens = statement.tokens
    index = find_word(tokens, keyword)
    if index == -1:
        return None
    index += 1
    while index < len(tokens):
        token = tokens[index]
        if token.kind == WORD and token.text.upper() in ("IF", "NOT", "EXISTS", "ONLY"):
            index += 1
            continue
        if token.kind == WORD and token.text.upper() == "CONCURRENTLY":
            index += 1
            continue
        break
    return read_qualified_name(tokens, index)


def words(statement: Statement) -> list[tuple[int, str]]:
    """All bare words with their token index."""
    return [(idx, token.text.upper()) for idx, token in enumerate(statement.tokens) if token.kind == WORD]
