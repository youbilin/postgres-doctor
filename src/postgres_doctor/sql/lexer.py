"""Dependency-free, PostgreSQL-aware SQL tokenizer.

Regular expressions over raw SQL are the number one source of false positives in
static database linters: ``-- CREATE INDEX ...`` inside a comment, a migration
that stores DDL in a string literal, or a function body wrapped in dollar quotes
all fool line based scanning. This module implements the actual PostgreSQL
lexical rules so every rule downstream works on tokens with exact source
offsets.

Supported lexical features:

* line comments (two dashes to end of line)
* nested block comments, which PostgreSQL nests
* single quoted strings with doubled quote escaping (``it''s``)
* escape strings (backslash escapes) and Unicode escaped strings
* dollar quoted bodies with an optional tag
* quoted identifiers with doubled quote escaping
* positional parameters, numbers, casts and multi character operators
"""

from __future__ import annotations

import re
from dataclasses import dataclass

WORD = "word"
QIDENT = "qident"
STRING = "string"
NUMBER = "number"
PUNCT = "punct"
OP = "op"
PARAM = "param"

_ASCII_PUNCT = set("(),;.[]")
_SINGLE_OPS = set("+-*/<>=~!@#%^&|`?")

# Longest first so a three character operator wins over its two character prefix.
_MULTI_OPS = tuple(
    sorted(
        (
            "!~~*",
            "~~*",
            "->>",
            "#>>",
            "<<=",
            ">>=",
            "::",
            ":=",
            "<=",
            ">=",
            "<>",
            "!=",
            "||",
            "->",
            "#>",
            "@>",
            "<@",
            "?&",
            "?|",
            "<<",
            ">>",
            "&&",
            "~~",
            "!~~",
            "~*",
            "!~*",
            "!~",
        ),
        key=len,
        reverse=True,
    )
)

_WORD_RE = re.compile(r"[A-Za-z_\u0080-\uffff][A-Za-z0-9_$\u0080-\uffff]*")
_NUMBER_RE = re.compile(r"0[xX][0-9a-fA-F]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_DOLLAR_TAG_RE = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$")
_PARAM_RE = re.compile(r"\$[0-9]+")

_BACKSLASH = chr(92)
_NEWLINE = chr(10)


def _is_word_char(char: str) -> bool:
    return char.isalnum() or char in "_$"


@dataclass(frozen=True, slots=True)
class Token:
    """A single lexical unit with exact source offsets."""

    kind: str
    text: str
    line: int
    column: int
    start: int
    end: int

    @property
    def upper(self) -> str:
        return self.text.upper()

    def matches(self, *words: str) -> bool:
        """True when this is a bare word equal (case-insensitively) to one of *words*."""
        return self.kind == WORD and self.text.upper() in words


def _scan_string(sql: str, index: int, escape: bool) -> int:
    """Return the offset just past the closing quote of the string at *index*."""
    length = len(sql)
    cursor = index + 1
    while cursor < length:
        current = sql[cursor]
        if escape and current == _BACKSLASH:
            cursor += 2
            continue
        if current == "'":
            if cursor + 1 < length and sql[cursor + 1] == "'":
                cursor += 2
                continue
            return cursor + 1
        cursor += 1
    return length


def _scan_identifier(sql: str, index: int) -> int:
    """Return the offset just past the closing double quote of the identifier."""
    length = len(sql)
    cursor = index + 1
    while cursor < length:
        if sql[cursor] == '"':
            if cursor + 1 < length and sql[cursor + 1] == '"':
                cursor += 2
                continue
            return cursor + 1
        cursor += 1
    return length


def _scan_block_comment(sql: str, index: int) -> int:
    """Return the offset just past a (possibly nested) block comment."""
    length = len(sql)
    depth = 1
    cursor = index + 2
    while cursor < length and depth:
        if sql.startswith("/*", cursor):
            depth += 1
            cursor += 2
        elif sql.startswith("*/", cursor):
            depth -= 1
            cursor += 2
        else:
            cursor += 1
    return cursor


def tokenize(sql: str) -> list[Token]:
    """Split *sql* into tokens, dropping whitespace and comments."""
    # A UTF-8 BOM is invisible but would otherwise become an operator token and
    # strip the first statement of its leading keyword.
    if sql.startswith("\ufeff"):
        sql = "  " + sql[1:]
    tokens: list[Token] = []
    index = 0
    length = len(sql)
    line = 1
    line_start = 0

    def advance(start: int, end: int) -> None:
        nonlocal line, line_start
        newlines = sql.count(_NEWLINE, start, end)
        if newlines:
            line += newlines
            line_start = sql.rfind(_NEWLINE, start, end) + 1

    while index < length:
        char = sql[index]

        if char == _NEWLINE:
            index += 1
            line += 1
            line_start = index
            continue
        if char in " \t\r\f\v":
            index += 1
            continue

        column = index - line_start + 1

        if char == "-" and sql.startswith("--", index):
            newline = sql.find(_NEWLINE, index)
            index = length if newline == -1 else newline
            continue

        if char == "/" and sql.startswith("/*", index):
            cursor = _scan_block_comment(sql, index)
            advance(index, cursor)
            index = cursor
            continue

        if char == "'":
            escape = False
            if index > 0 and sql[index - 1] in "eE":
                escape = index - 1 == 0 or not _is_word_char(sql[index - 2])
            cursor = _scan_string(sql, index, escape)
            tokens.append(Token(STRING, sql[index:cursor], line, column, index, cursor))
            advance(index, cursor)
            index = cursor
            continue

        if char == '"':
            cursor = _scan_identifier(sql, index)
            tokens.append(Token(QIDENT, sql[index:cursor], line, column, index, cursor))
            advance(index, cursor)
            index = cursor
            continue

        if char == "$":
            tag_match = _DOLLAR_TAG_RE.match(sql, index)
            if tag_match:
                tag = tag_match.group(0)
                closing = sql.find(tag, tag_match.end())
                cursor = length if closing == -1 else closing + len(tag)
                tokens.append(Token(STRING, sql[index:cursor], line, column, index, cursor))
                advance(index, cursor)
                index = cursor
                continue
            param_match = _PARAM_RE.match(sql, index)
            if param_match:
                cursor = param_match.end()
                tokens.append(Token(PARAM, sql[index:cursor], line, column, index, cursor))
                index = cursor
                continue

        word_match = _WORD_RE.match(sql, index)
        if word_match:
            cursor = word_match.end()
            word = sql[index:cursor]
            # A string prefix (E'..', U&'..') belongs to the literal, not to a word token.
            if word.upper() in ("E", "U&") and cursor < length and sql[cursor] == "'":
                escape = word.upper() == "E"
                string_end = _scan_string(sql, cursor, escape)
                tokens.append(Token(STRING, sql[index:string_end], line, column, index, string_end))
                advance(index, string_end)
                index = string_end
                continue
            tokens.append(Token(WORD, word, line, column, index, cursor))
            index = cursor
            continue

        if char.isdigit() or (char == "." and index + 1 < length and sql[index + 1].isdigit()):
            number_match = _NUMBER_RE.match(sql, index)
            if number_match:
                cursor = number_match.end()
                tokens.append(Token(NUMBER, sql[index:cursor], line, column, index, cursor))
                index = cursor
                continue

        if char in _ASCII_PUNCT:
            tokens.append(Token(PUNCT, char, line, column, index, index + 1))
            index += 1
            continue

        matched_op = None
        for candidate in _MULTI_OPS:
            if sql.startswith(candidate, index):
                matched_op = candidate
                break
        if matched_op:
            cursor = index + len(matched_op)
            tokens.append(Token(OP, matched_op, line, column, index, cursor))
            index = cursor
            continue

        # Single operator characters and unknown characters both stay as operator
        # tokens so byte offsets never drift.
        tokens.append(Token(OP, char, line, column, index, index + 1))
        index += 1

    return tokens
