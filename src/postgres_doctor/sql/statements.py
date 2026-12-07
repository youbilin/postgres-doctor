"""Statement segmentation on top of the token stream."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

from postgres_doctor.sql.lexer import PUNCT, WORD, Token, tokenize

TRANSACTION_STARTERS = frozenset({"BEGIN", "START"})
TRANSACTION_ENDERS = frozenset({"COMMIT", "ROLLBACK", "END", "ABORT"})
TRANSACTION_CONTROLS = TRANSACTION_STARTERS | TRANSACTION_ENDERS | {"SAVEPOINT", "RELEASE"}


@dataclass
class Statement:
    """One ``;`` delimited SQL statement with its source span."""

    index: int
    tokens: list[Token]
    text: str
    start: int
    end: int
    line: int
    end_line: int
    in_transaction: bool = False
    is_transaction_control: bool = False

    @cached_property
    def words(self) -> list[str]:
        return [token.text.upper() for token in self.tokens if token.kind == WORD]

    @property
    def verb(self) -> str:
        return self.words[0] if self.words else ""

    def starts_with(self, *sequence: str) -> bool:
        """Case-insensitive prefix match over the *word* tokens only."""
        words = self.words
        if len(words) < len(sequence):
            return False
        return all(word == expected for word, expected in zip(words, sequence, strict=False))

    def contains(self, *sequence: str) -> bool:
        """True when *sequence* appears as consecutive word tokens anywhere."""
        return find_sequence(self.tokens, sequence) != -1

    def line_of(self, token: Token) -> int:
        return token.line


def find_sequence(tokens: list[Token], sequence: tuple[str, ...] | list[str]) -> int:
    """Return the index of the first consecutive word-token match, skipping punctuation/ops."""
    if not sequence:
        return -1
    wanted = [item.upper() for item in sequence]
    word_positions = [idx for idx, token in enumerate(tokens) if token.kind == WORD]
    words = [tokens[idx].text.upper() for idx in word_positions]
    size = len(wanted)
    for offset in range(0, len(words) - size + 1):
        if words[offset : offset + size] == wanted:
            return word_positions[offset]
    return -1


def split_statements(sql: str, tokens: list[Token] | None = None) -> list[Statement]:
    """Split SQL text into statements while tracking explicit transaction blocks."""
    tokens = tokenize(sql) if tokens is None else tokens
    statements: list[Statement] = []
    current: list[Token] = []
    depth = 0
    opened = 0
    in_transaction = False

    def finalize() -> None:
        nonlocal in_transaction
        if not current:
            return
        words = [token.text.upper() for token in current if token.kind == WORD]
        verb = words[0] if words else ""
        control = verb in TRANSACTION_CONTROLS
        if verb in TRANSACTION_ENDERS:
            in_transaction = False
        start = current[0].start
        end = current[-1].end
        statement = Statement(
            index=len(statements),
            tokens=list(current),
            text=sql[start:end],
            start=start,
            end=end,
            line=current[0].line,
            end_line=current[-1].line,
            in_transaction=in_transaction and not control,
            is_transaction_control=control,
        )
        statements.append(statement)
        if verb in TRANSACTION_STARTERS:
            # A bare ``START`` only opens a transaction with TRANSACTION after it;
            # in migrations this is safe to assume.
            in_transaction = True
        current.clear()

    for token in tokens:
        if token.kind == PUNCT and token.text == "(":
            depth += 1
        elif token.kind == PUNCT and token.text == ")":
            depth = max(0, depth - 1)
        if token.kind == PUNCT and token.text == ";" and depth == 0:
            finalize()
            opened = 0
            continue
        current.append(token)
        opened += 1

    finalize()
    return statements
