"""Query and index hygiene rules (PG101-PG119)."""

from __future__ import annotations

from collections.abc import Iterator

from postgres_doctor.models import Finding
from postgres_doctor.rules.base import FileContext, RuleMeta
from postgres_doctor.sql.lexer import WORD
from postgres_doctor.sql.util import (
    find_word,
    is_punct,
    is_word,
    read_qualified_name,
    skip_parenthesised,
    unquote,
)

PG101 = RuleMeta(
    id="PG101",
    title="SELECT * in production SQL",
    severity="warning",
    penalty=8,
    category="query",
    summary="SELECT * breaks covering indexes, transfers unused bytes and silently changes shape when a column is added.",
    fix="List only the columns the caller needs.",
    max_penalty=24,
)

PG102 = RuleMeta(
    id="PG102",
    title="UPDATE or DELETE without WHERE",
    severity="error",
    penalty=25,
    category="query",
    summary="An UPDATE/DELETE with no WHERE clause rewrites or deletes every row in the table.",
    fix="Add a WHERE clause; if a full rewrite is intended, do it in explicit batches.",
    max_penalty=50,
)

PG103 = RuleMeta(
    id="PG103",
    title="Leading wildcard LIKE",
    severity="warning",
    penalty=8,
    category="query",
    summary="LIKE '%term' cannot use a B-tree index and degrades to a sequential scan on large tables.",
    fix="Use a trigram index (pg_trgm GIN) or a dedicated full-text/search column.",
    max_penalty=24,
)

PG104 = RuleMeta(
    id="PG104",
    title="ORDER BY without LIMIT",
    severity="info",
    penalty=5,
    category="query",
    summary="An unbounded ORDER BY forces a full sort and can spill to disk.",
    fix="Add LIMIT/OFFSET, or make sure a matching index exists.",
    max_penalty=10,
)

PG105 = RuleMeta(
    id="PG105",
    title="NOT IN with a subquery",
    severity="warning",
    penalty=8,
    category="query",
    summary="NOT IN (subquery) returns no rows when the subquery yields NULL and is usually the slowest plan.",
    fix="Rewrite as NOT EXISTS (SELECT 1 ...) or add NOT NULL filters.",
    max_penalty=16,
)

PG106 = RuleMeta(
    id="PG106",
    title="Function on an indexed column in WHERE",
    severity="warning",
    penalty=8,
    category="query",
    summary="WHERE date(created_at) = ... or lower(email) = ... makes a plain B-tree index unusable.",
    fix="Rewrite as a range predicate, or add an expression index matching the function.",
    max_penalty=24,
)

PG107 = RuleMeta(
    id="PG107",
    title="Cardinality N+1 loop in SQL",
    severity="info",
    penalty=5,
    category="query",
    summary="Repeating a single-row SELECT per value scales linearly with rows and saturates the connection pool.",
    fix="Rewrite as one set-based query with IN (...) or a JOIN / lateral join.",
    max_penalty=10,
)

PG108 = RuleMeta(
    id="PG108",
    title="Cartesian JOIN without a predicate",
    severity="warning",
    penalty=12,
    category="query",
    summary="A comma-join with no join predicate produces a cross product that explodes in row count.",
    fix="Use explicit JOIN ... ON, or add the missing join predicate.",
    max_penalty=24,
)

PG109 = RuleMeta(
    id="PG109",
    title="Implicit type cast in a JOIN/USING",
    severity="info",
    penalty=5,
    category="query",
    summary="Joining columns of different types (text = uuid/bigint) prevents index usage and can error at runtime.",
    fix="Use matching column types and explicit casts on the constant side only.",
    max_penalty=10,
)

PG110 = RuleMeta(
    id="PG110",
    title="DISTINCT used to mask a fan-out",
    severity="info",
    penalty=4,
    category="query",
    summary="SELECT DISTINCT over a join usually hides a duplicate-row bug and adds a mandatory sort.",
    fix="Fix the join cardinality, or GROUP BY the true key.",
    max_penalty=8,
)

QUERY_RULES: tuple[RuleMeta, ...] = (PG101, PG102, PG103, PG104, PG105, PG106, PG107, PG108, PG109, PG110)

_WHERE_BOUNDARY = {"ORDER", "LIMIT", "GROUP", "UNION", "RETURNING", "OFFSET", "FETCH"}
_FUNCTION_ON_COLUMN = {
    "DATE",
    "LOWER",
    "UPPER",
    "TRIM",
    "SUBSTR",
    "SUBSTRING",
    "EXTRACT",
    "TO_CHAR",
    "COALESCE",
    "CAST",
    "ABS",
    "ROUND",
}


def _select_statements(ctx: FileContext) -> Iterator:
    for statement in ctx.statements:
        if statement.verb not in {"SELECT", "WITH"}:
            continue
        if not statement.contains("SELECT"):
            continue
        yield statement


def _select_star(ctx: FileContext) -> Iterator[Finding]:
    for statement in _select_statements(ctx):
        tokens = statement.tokens
        for index, token in enumerate(tokens):
            if not is_word(token, "SELECT"):
                continue
            # Skip ``SELECT COUNT(*)`` and friends: the star must be a bare projection.
            nxt = index + 1
            if nxt < len(tokens) and is_word(tokens[nxt], "DISTINCT", "ALL"):
                nxt += 1
            if nxt >= len(tokens):
                continue
            if tokens[nxt].kind == "op" and tokens[nxt].text == "*":
                yield ctx.finding(
                    PG101,
                    "SELECT * returns every column: it defeats covering indexes and breaks on schema drift.",
                    line=tokens[nxt].line,
                    column=tokens[nxt].column,
                )
            elif is_punct(tokens[nxt], "(") and nxt + 2 < len(tokens):
                pass


def _unqualified_mutation(ctx: FileContext) -> Iterator[Finding]:
    for statement in ctx.statements:
        if statement.verb not in {"UPDATE", "DELETE"}:
            continue
        if statement.contains("WHERE"):
            continue
        first = statement.tokens[0]
        if statement.verb == "DELETE" and statement.contains("USING"):
            detail = "DELETE ... USING without WHERE can touch every row of the target table."
        elif statement.verb == "UPDATE" and statement.contains("FROM"):
            detail = "UPDATE ... FROM without WHERE can touch every row of the target table."
        else:
            detail = f"{statement.verb} without a WHERE clause affects every row in the table."
        yield ctx.finding(
            PG102,
            detail,
            line=first.line,
            column=first.column,
        )


def _leading_wildcard_like(ctx: FileContext) -> Iterator[Finding]:
    tokens = ctx.tokens
    for index, token in enumerate(tokens):
        if not is_word(token, "LIKE", "ILIKE"):
            continue
        if index + 1 >= len(tokens):
            continue
        literal = tokens[index + 1]
        if literal.kind != "string":
            continue
        value = literal.text.strip("'")
        if value.startswith("%"):
            yield ctx.finding(
                PG103,
                f"{token.text.upper()} '{value[:24]}' starts with a wildcard and cannot use a B-tree index.",
                line=token.line,
                column=token.column,
            )


def _order_without_limit(ctx: FileContext) -> Iterator[Finding]:
    for statement in _select_statements(ctx):
        if statement.contains("LIMIT") or statement.contains("FETCH", "FIRST"):
            continue
        if not statement.contains("ORDER", "BY"):
            continue
        order_pos = find_word(statement.tokens, "ORDER")
        if order_pos == -1:
            continue
        yield ctx.finding(
            PG104,
            "ORDER BY without LIMIT sorts the whole result set; on a large table this spills to disk.",
            line=statement.tokens[order_pos].line,
            column=statement.tokens[order_pos].column,
        )


def _not_in_subquery(ctx: FileContext) -> Iterator[Finding]:
    for statement in ctx.statements:
        tokens = statement.tokens
        for index, token in enumerate(tokens):
            if not is_word(token, "NOT"):
                continue
            if index + 1 >= len(tokens) or not is_word(tokens[index + 1], "IN"):
                continue
            if index + 2 >= len(tokens) or not is_punct(tokens[index + 2], "("):
                continue
            end = skip_parenthesised(tokens, index + 2)
            inner = [tok for tok in tokens[index + 3 : end - 1] if tok.kind == WORD]
            if any(tok.text.upper() == "SELECT" for tok in inner):
                yield ctx.finding(
                    PG105,
                    "NOT IN (subquery) returns zero rows if the subquery produces NULL and is rarely the best plan.",
                    line=token.line,
                    column=token.column,
                )


def _function_on_column(ctx: FileContext) -> Iterator[Finding]:
    tokens = ctx.tokens
    for index, token in enumerate(tokens):
        if token.kind != WORD or token.text.upper() not in _FUNCTION_ON_COLUMN:
            continue
        if index + 1 >= len(tokens) or not is_punct(tokens[index + 1], "("):
            continue
        end = skip_parenthesised(tokens, index + 1)
        args = tokens[index + 2 : end - 1]
        if len(args) != 1 or args[0].kind != WORD:
            continue
        after = end
        if after >= len(tokens) or tokens[after].kind != "op" or tokens[after].text not in {"=", "<", ">", "<=", ">="}:
            continue
        # Only flag when it appears inside a WHERE clause context.
        preceding = [tok.text.upper() for tok in tokens[max(0, index - 40) : index] if tok.kind == WORD]
        if "WHERE" not in preceding and "AND" not in preceding:
            continue
        yield ctx.finding(
            PG106,
            f"{token.text.upper()}() applied to the column '{args[0].text}' in a WHERE predicate prevents index usage.",
            line=token.line,
            column=token.column,
        )


def _cardinality_loop(ctx: FileContext) -> Iterator[Finding]:
    """PG107: a repeated single-row SELECT is an N+1 loop — but only in application SQL.

    pgTAP assertion scripts (`SELECT database_privs_are(...)`) and migration
    verification files consist of dozens of one-line SELECTs by design. Requiring
    every statement to be a plain single-table SELECT with a literal/parameter
    value keeps assertions and DDL-adjacent queries out of the heuristic.
    """
    statements = ctx.statements
    if len(statements) < 6:
        return
    selects = [
        item
        for item in statements
        if item.verb == "SELECT" and not item.contains("FROM", "pg_") and item.contains("FROM")
    ]
    if len(selects) < 5:
        return

    shapes: dict[str, int] = {}
    for statement in selects:
        shape = " ".join(
            "?" if token.kind in {"number", "string", "param"} else token.text.upper()
            for token in statement.tokens
        )
        shapes[shape] = shapes.get(shape, 0) + 1

    repeated = [(shape, count) for shape, count in shapes.items() if count >= 5]
    if not repeated:
        return
    yield ctx.finding(
        PG107,
        f"{repeated[0][1]} near-identical single-row SELECT statements detected: this is an N+1 loop per value.",
        line=selects[0].tokens[0].line,
        column=selects[0].tokens[0].column,
    )


def _cross_join(ctx: FileContext) -> Iterator[Finding]:
    for statement in ctx.statements:
        if statement.verb != "SELECT":
            continue
        from_index = find_word(statement.tokens, "FROM")
        if from_index == -1:
            continue
        depth = 0
        tables = 1
        has_join = False
        has_where = False
        for token in statement.tokens[from_index:]:
            if is_punct(token, "("):
                depth += 1
            elif is_punct(token, ")"):
                depth = max(0, depth - 1)
            elif depth == 0 and is_word(token, "JOIN"):
                has_join = True
            elif depth == 0 and is_punct(token, ","):
                tables += 1
            elif depth == 0 and is_word(token, "WHERE"):
                has_where = True
                break
            elif depth == 0 and is_word(token, "GROUP", "ORDER", "LIMIT", "UNION"):
                break
        if tables >= 2 and not has_join and not has_where:
            yield ctx.finding(
                PG108,
                f"Comma separated FROM with {tables} tables and no join predicate or WHERE produces a cartesian product.",
                line=statement.tokens[from_index].line,
                column=statement.tokens[from_index].column,
            )


def _distinct_fanout(ctx: FileContext) -> Iterator[Finding]:
    for statement in ctx.statements:
        if statement.verb != "SELECT" or not statement.contains("DISTINCT"):
            continue
        if not (statement.contains("JOIN") or statement.contains("LEFT") or statement.contains("INNER")):
            continue
        pos = find_word(statement.tokens, "DISTINCT")
        yield ctx.finding(
            PG110,
            "SELECT DISTINCT over a JOIN usually hides a duplicate-row fan-out and forces an extra sort.",
            line=statement.tokens[pos].line,
            column=statement.tokens[pos].column,
        )


def check_index_hygiene(ctx: FileContext) -> Iterator[Finding]:
    """Run every query/index hygiene rule against a parsed file."""
    yield from _select_star(ctx)
    yield from _unqualified_mutation(ctx)
    yield from _leading_wildcard_like(ctx)
    yield from _order_without_limit(ctx)
    yield from _not_in_subquery(ctx)
    yield from _function_on_column(ctx)
    yield from _cardinality_loop(ctx)
    yield from _cross_join(ctx)
    yield from _distinct_fanout(ctx)
