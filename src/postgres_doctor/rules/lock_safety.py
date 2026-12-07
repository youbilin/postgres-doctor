"""Lock safety rules: DDL that blocks writes or rewrites big tables (PG001-PG019).

Every check works on parsed statements, so a commented out or string-embedded
``CREATE INDEX`` no longer triggers a false positive.
"""

from __future__ import annotations

from collections.abc import Iterator

from postgres_doctor.models import Finding
from postgres_doctor.rules.base import FileContext, RuleMeta
from postgres_doctor.sql.lexer import OP, PUNCT, STRING, WORD, Token
from postgres_doctor.sql.statements import Statement
from postgres_doctor.sql.util import (
    find_punct,
    find_word,
    index_depth,
    is_punct,
    is_word,
    read_qualified_name,
    skip_parenthesised,
    table_reference,
    unquote,
)

PG001 = RuleMeta(
    id="PG001",
    title="CREATE INDEX without CONCURRENTLY",
    severity="error",
    penalty=20,
    category="lock",
    summary="A plain CREATE INDEX takes a SHARE lock and blocks every write to the table for the whole build.",
    fix="Use CREATE INDEX CONCURRENTLY outside a transaction block; on huge tables run it in a separate migration.",
    max_penalty=20,
)

PG002 = RuleMeta(
    id="PG002",
    title="ADD COLUMN NOT NULL without a safe default",
    severity="error",
    penalty=20,
    category="lock",
    summary=(
        "ALTER TABLE ... ADD COLUMN ... NOT NULL without a constant DEFAULT fails on non-empty tables, "
        "or rewrites the whole table on PostgreSQL 10 and earlier."
    ),
    fix=(
        "Add the column nullable with a constant DEFAULT, backfill in batches, then "
        "SET NOT NULL after a validating CHECK constraint."
    ),
    max_penalty=40,
)

PG003 = RuleMeta(
    id="PG003",
    title="CONCURRENTLY inside a transaction block",
    severity="error",
    penalty=20,
    category="lock",
    summary="CREATE/DROP INDEX CONCURRENTLY and REINDEX CONCURRENTLY cannot run inside BEGIN ... COMMIT.",
    fix="Move the CONCURRENTLY statement out of the explicit transaction block.",
    max_penalty=20,
)

PG004 = RuleMeta(
    id="PG004",
    title="ALTER TABLE without lock_timeout",
    severity="warning",
    penalty=12,
    category="lock",
    summary=(
        "An ALTER TABLE without a preceding SET lock_timeout can queue behind a long query and then "
        "block every later query on the table."
    ),
    fix="Prepend SET lock_timeout = '3s'; SET statement_timeout = '0'; to the migration.",
    max_penalty=12,
)

PG005 = RuleMeta(
    id="PG005",
    title="Destructive DDL",
    severity="error",
    penalty=25,
    category="lock",
    summary="DROP TABLE / DROP COLUMN / TRUNCATE permanently destroys data and takes an ACCESS EXCLUSIVE lock.",
    fix="Ship a deprecating release first, or gate the statement behind an explicit, reversible data migration.",
    max_penalty=50,
)

PG006 = RuleMeta(
    id="PG006",
    title="Non-constant column DEFAULT",
    severity="error",
    penalty=20,
    category="lock",
    summary=(
        "A non-constant DEFAULT (now(), random(), gen_random_uuid(), a subquery) forces a full table "
        "rewrite on every PostgreSQL version."
    ),
    fix="Backfill the column in batches, then set a constant DEFAULT, or use a trigger / generated column.",
    max_penalty=40,
)

PG007 = RuleMeta(
    id="PG007",
    title="Rewriting ALTER COLUMN TYPE",
    severity="warning",
    penalty=15,
    category="lock",
    summary=(
        "ALTER COLUMN TYPE rewrites and exclusively locks the table unless the cast is binary coercible "
        "or the type size is only widened (PG 9.2+)."
    ),
    fix="Create a new column, dual write, backfill in batches, then swap and drop the old column.",
    max_penalty=30,
)

PG008 = RuleMeta(
    id="PG008",
    title="Several CONCURRENTLY builds in one migration",
    severity="warning",
    penalty=10,
    category="lock",
    summary=(
        "Migration runners (Rails, Alembic, Supabase, Flyway) wrap a whole file in one transaction. A second "
        "CONCURRENTLY statement in the same file fails with 'CREATE INDEX CONCURRENTLY cannot run inside a "
        "transaction block' even when each statement looks correct."
    ),
    fix="Ship one CONCURRENTLY statement per migration file, or mark the file non-transactional.",
    max_penalty=10,
)

PG009 = RuleMeta(
    id="PG009",
    title="VALIDATE CONSTRAINT without NOT VALID",
    severity="warning",
    penalty=12,
    category="lock",
    summary="Adding a CHECK or FOREIGN KEY constraint without NOT VALID scans and locks the whole table.",
    fix="ADD CONSTRAINT ... NOT VALID, then VALIDATE CONSTRAINT in a second, cheap statement.",
    max_penalty=24,
)

PG010 = RuleMeta(
    id="PG010",
    title="Foreign key without an index",
    severity="warning",
    penalty=10,
    category="lock",
    summary=(
        "A foreign key without an index on the referencing column makes every parent DELETE/UPDATE "
        "scan the child table, and locks propagate to the child."
    ),
    fix="Add CREATE INDEX CONCURRENTLY on the referencing column before creating the constraint.",
    max_penalty=20,
)

PG011 = RuleMeta(
    id="PG011",
    title="Unsafe ALTER TYPE ... ADD VALUE",
    severity="error",
    penalty=15,
    category="lock",
    summary=(
        "Before PostgreSQL 12 ALTER TYPE ... ADD VALUE cannot run inside a transaction block at all; on 12+ it "
        "can, but the new value stays unusable until the transaction commits, so a later statement in the same "
        "migration that compares against it fails."
    ),
    fix="Run the enum change in its own migration, then use the new value in a later one.",
    max_penalty=15,
)

PG012 = RuleMeta(
    id="PG012",
    title="VACUUM FULL / CLUSTER on a live table",
    severity="error",
    penalty=20,
    category="lock",
    summary="VACUUM FULL and CLUSTER take an ACCESS EXCLUSIVE lock for the entire rewrite.",
    fix="Use pg_repack, or schedule during a maintenance window with a monitored lock_timeout.",
    max_penalty=20,
)


PG013 = RuleMeta(
    id="PG013",
    title="ADD COLUMN followed by an UPDATE in one migration",
    severity="info",
    penalty=6,
    category="lock",
    summary=(
        "Adding a column and immediately updating every row in the same migration rewrites the table twice "
        "under two exclusive locks, and the UPDATE runs inside the DDL transaction."
    ),
    fix="Ship the column, then backfill in batches from a job or a separate migration.",
    max_penalty=12,
)

PG014 = RuleMeta(
    id="PG014",
    title="CREATE TABLE without a primary key",
    severity="warning",
    penalty=10,
    category="lock",
    summary=(
        "A table without a primary key cannot be logically replicated, blocks most UPDATE/DELETE write "
        "paths efficiently, and makes row-level security policies ambiguous."
    ),
    fix="Declare an explicit PRIMARY KEY (prefer a natural key or a generated uuid/bigint identity).",
    max_penalty=20,
)

PG015 = RuleMeta(
    id="PG015",
    title="VALIDATE CONSTRAINT missing after NOT VALID",
    severity="info",
    penalty=5,
    category="lock",
    summary=(
        "A constraint added with NOT VALID is never enforced for existing rows until VALIDATE CONSTRAINT "
        "runs, so the data can drift while the schema claims to be validated."
    ),
    fix="Add a follow-up migration that runs ALTER TABLE ... VALIDATE CONSTRAINT.",
    max_penalty=5,
)


DDL_LOCK_RULES: tuple[RuleMeta, ...] = (
    PG001,
    PG002,
    PG003,
    PG004,
    PG005,
    PG006,
    PG007,
    PG008,
    PG009,
    PG010,
    PG011,
    PG012,
    PG013,
    PG014,
    PG015,
)

_NON_CONSTANT_DEFAULT_WORDS = frozenset(
    {
        "NOW",
        "CURRENT_TIMESTAMP",
        "CURRENT_DATE",
        "CURRENT_TIME",
        "CLOCK_TIMESTAMP",
        "STATEMENT_TIMESTAMP",
        "TRANSACTION_TIMESTAMP",
        "TIMEOFDAY",
        "RANDOM",
        "GEN_RANDOM_UUID",
        "UUID_GENERATE_V4",
        "NEXTVAL",
        "TXID_CURRENT",
        "PG_BACKEND_PID",
    }
)

_LOCK_TIMEOUT_WORDS = ("LOCK_TIMEOUT",)


def _alter_table_statements(ctx: FileContext) -> Iterator[Statement]:
    for statement in ctx.statements:
        if statement.starts_with("ALTER", "TABLE"):
            yield statement


def _create_index(ctx: FileContext) -> Iterator[Finding]:
    for statement in ctx.statements:
        tokens = statement.tokens
        head = find_word(tokens, "CREATE")
        if head == -1 or head > 1:
            continue
        index_pos = find_word(tokens, "INDEX", start=head)
        if index_pos == -1:
            continue
        between = [token.text.upper() for token in tokens[head + 1 : index_pos] if token.kind == WORD]
        if not set(between).issubset({"UNIQUE", "INDEX"}):
            continue
        on_pos = find_word(tokens, "ON", start=index_pos)
        modifier_zone = tokens[index_pos:on_pos] if on_pos != -1 else tokens[index_pos:]
        using_concurrently = any(token.matches("CONCURRENTLY") for token in modifier_zone)
        if using_concurrently:
            continue
        name = read_qualified_name(tokens, index_pos + 1)
        table_pos = find_word(tokens, "ON", start=index_pos)
        table = read_qualified_name(tokens, table_pos + 1) if table_pos != -1 else None
        label = table.display if table else (name.display if name else "the target table")
        yield ctx.finding(
            PG001,
            f"CREATE INDEX on '{label}' is not CONCURRENTLY: it holds a SHARE lock and blocks writes for the whole build.",
            line=statement.tokens[head].line,
            column=statement.tokens[head].column,
        )


def _add_column_not_null(ctx: FileContext) -> Iterator[Finding]:
    """PG002 (no default at all) and PG006 (volatile default forces a rewrite)."""
    for statement in _alter_table_statements(ctx):
        tokens = statement.tokens
        for action_pos in _alter_actions(tokens):
            action = tokens[action_pos:]
            add_pos = find_word(action, "ADD")
            if add_pos == -1 or add_pos > 1:
                continue
            column_pos = find_word(action, "COLUMN", start=add_pos)
            scan_start = add_pos + 1
            if column_pos != -1 and column_pos <= add_pos + 2:
                scan_start = column_pos + 1
            if scan_start < len(action) and action[scan_start].matches("IF"):
                scan_start += 1
                if scan_start < len(action) and action[scan_start].matches("NOT"):
                    scan_start += 1
                if scan_start < len(action) and action[scan_start].matches("EXISTS"):
                    scan_start += 1

            column = read_qualified_name(action, scan_start)
            column_name = column.display if column else "the new column"
            anchor = action[scan_start] if scan_start < len(action) else statement.tokens[0]

            default_pos = find_word(action, "DEFAULT")
            has_default = default_pos != -1
            not_null_pos = find_word(action, "NOT")
            has_not_null = (
                not_null_pos != -1
                and not_null_pos + 1 < len(action)
                and is_word(action[not_null_pos + 1], "NULL")
            )

            if has_default and not _default_is_constant(action, default_pos):
                yield ctx.finding(
                    PG006,
                    f"ADD COLUMN '{column_name}' uses a volatile DEFAULT, which rewrites the entire table under an exclusive lock.",
                    line=action[default_pos].line,
                    column=action[default_pos].column,
                )
                continue

            # PostgreSQL 10 and earlier rewrite the whole table even for a constant
            # DEFAULT; 11+ stores it as metadata only, so this is a real finding only
            # when the project targets an older server.
            if (
                has_default
                and has_not_null
                and ctx.config.target_version < 11
                and _default_is_constant(action, default_pos)
            ):
                yield ctx.finding(
                    PG006,
                    (
                        f"ADD COLUMN '{column_name}' NOT NULL DEFAULT ... rewrites the whole table on "
                        f"PostgreSQL {ctx.config.target_version} (metadata-only from 11 onwards)."
                    ),
                    line=action[default_pos].line,
                    column=action[default_pos].column,
                    suggestion=(
                        "On PostgreSQL 10 and earlier: add the column nullable, backfill in batches, "
                        "then SET NOT NULL."
                    ),
                )
                continue

            if has_not_null and not has_default:
                yield ctx.finding(
                    PG002,
                    f"ADD COLUMN '{column_name}' NOT NULL without DEFAULT fails on a non-empty table.",
                    line=anchor.line,
                    column=anchor.column,
                )


def _alter_actions(tokens: list[Token]) -> list[int]:
    """Positions of ``ALTER TABLE <name>`` action keywords at paren depth 0."""
    if len(tokens) < 3:
        return []
    depths = index_depth(tokens)
    table_pos = find_word(tokens, "TABLE")
    if table_pos == -1:
        return []
    cursor = table_pos + 1
    while cursor < len(tokens):
        token = tokens[cursor]
        if token.kind == WORD and token.text.upper() in ("IF", "NOT", "EXISTS", "ONLY"):
            cursor += 1
            continue
        break
    name = read_qualified_name(tokens, cursor)
    if name is None:
        return []
    positions = [name.end]
    action_words = {"ADD", "DROP", "ALTER", "SET", "RESET", "VALIDATE", "ENABLE", "DISABLE", "CLUSTER", "OWNER", "RENAME", "ATTACH", "DETACH"}
    index = name.end
    while index < len(tokens):
        token = tokens[index]
        if token.kind == PUNCT and token.text == "," and depths[index] == 0:
            positions.append(index + 1)
        elif token.kind == WORD and token.text.upper() in action_words and depths[index] == 0:
            if all(index != pos for pos in positions):
                positions.append(index)
        index += 1
    return sorted(set(positions))


def _default_is_constant(tokens: list[Token], default_pos: int) -> bool:
    index = default_pos + 1
    if index >= len(tokens):
        return True
    token = tokens[index]
    if token.kind in (STRING,):
        return True
    if token.kind == WORD and token.text.upper() in ("NULL", "TRUE", "FALSE"):
        return True
    if token.kind in ("number", "param"):
        return True
    if token.text.startswith("-") and index + 1 < len(tokens):
        return tokens[index + 1].kind == "number"
    if token.kind == WORD and token.text.upper() in _NON_CONSTANT_DEFAULT_WORDS:
        return False
    if token.kind == WORD and index + 1 < len(tokens) and is_punct(tokens[index + 1], "("):
        return False
    if token.kind == WORD and index + 1 < len(tokens) and tokens[index + 1].kind == OP and tokens[index + 1].text == "::":
        return True
    if token.kind == PUNCT and token.text == "(":
        inner_end = skip_parenthesised(tokens, index)
        return "SELECT" not in [tok.text.upper() for tok in tokens[index:inner_end] if tok.kind == WORD]
    return False


def _concurrently_in_transaction(ctx: FileContext) -> Iterator[Finding]:
    for statement in ctx.statements:
        if not statement.in_transaction:
            continue
        tokens = statement.tokens
        if not any(token.matches("CONCURRENTLY") for token in tokens):
            continue
        if not any(token.matches("INDEX", "REINDEX") for token in tokens):
            continue
        first = tokens[0]
        yield ctx.finding(
            PG003,
            "CONCURRENTLY cannot run inside a transaction block; the statement fails at runtime.",
            line=first.line,
            column=first.column,
        )


# Statement shapes that only touch the catalog. They take a brief ACCESS
# EXCLUSIVE lock and return immediately, so demanding a lock_timeout is noise.
# Deliberately narrow: ALTER COLUMN ... SET NOT NULL / SET DEFAULT / TYPE all
# scan the heap and must keep firing.
_METADATA_ONLY_SEQUENCES: tuple[tuple[str, ...], ...] = (
    ("ENABLE", "ROW", "LEVEL", "SECURITY"),
    ("DISABLE", "ROW", "LEVEL", "SECURITY"),
    ("FORCE", "ROW", "LEVEL", "SECURITY"),
    ("NO", "FORCE", "ROW", "LEVEL", "SECURITY"),
    ("OWNER", "TO"),
    ("RENAME", "TO"),
    ("RENAME", "CONSTRAINT"),
    ("RENAME", "COLUMN"),
    ("ATTACH", "PARTITION"),
    ("DETACH", "PARTITION"),
    ("CLUSTER", "ON"),
    ("REPLICA", "IDENTITY"),
    ("SET", "TABLESPACE"),
    ("SET", "LOGGED"),
    ("SET", "UNLOGGED"),
    ("SET", "SCHEMA"),
)


def _is_metadata_only_alter(statement: Statement) -> bool:
    """True when the statement's actions never scan the table heap."""
    tokens = statement.tokens
    actions = _alter_actions(tokens)
    if not actions:
        return True
    # Words of the first action, in order, starting at its first token.
    start = actions[0]
    words: tuple[str, ...] = tuple(
        token.text.upper()
        for token in tokens[start : start + 6]
        if token.kind == WORD
    )
    if not words:
        return True
    for sequence in _METADATA_ONLY_SEQUENCES:
        if words[: len(sequence)] == sequence:
            return True
    # `SET (fillfactor = 70)` / `RESET (autovacuum_enabled)` are storage params.
    if words[0] == "RESET":
        return True
    if words[0] == "SET" and start + 1 < len(tokens) and is_punct(tokens[start + 1], "("):
        return True
    return False


def _alter_without_lock_timeout(ctx: FileContext) -> Iterator[Finding]:
    """One finding per file: the risk is file level, not per table."""
    if ctx.has_sequence("SET", "LOCK_TIMEOUT"):
        return
    if "LOCK_TIMEOUT" in ctx.text.upper():
        return

    risky = [
        statement
        for statement in ctx.statements
        if statement.starts_with("ALTER", "TABLE") and not _is_metadata_only_alter(statement)
    ]
    if not risky:
        return

    first_alter = risky[0]
    table = table_reference(first_alter, "TABLE")
    label = table.display if table else "<unknown>"
    first = first_alter.tokens[0]
    yield ctx.finding(
        PG004,
        f"ALTER TABLE '{label}' runs without SET lock_timeout, so it can queue behind a long query and block every later query.",
        line=first.line,
        column=first.column,
    )


def _destructive_ddl(ctx: FileContext) -> Iterator[Finding]:
    for statement in ctx.statements:
        tokens = statement.tokens
        if statement.starts_with("DROP", "TABLE") or statement.starts_with("TRUNCATE"):
            verb = "TRUNCATE" if statement.verb == "TRUNCATE" else "DROP TABLE"
            table = read_qualified_name(tokens, 1 + (1 if statement.verb == "DROP" else 0))
            label = table.display if table else "the table"
            first = tokens[0]
            yield ctx.finding(
                PG005,
                f"{verb} on '{label}' destroys data permanently and takes an ACCESS EXCLUSIVE lock.",
                line=first.line,
                column=first.column,
            )
            continue
        if statement.starts_with("ALTER", "TABLE") and statement.contains("DROP", "COLUMN"):
            col_pos = find_word(tokens, "COLUMN")
            column = read_qualified_name(tokens, col_pos + 1) if col_pos != -1 else None
            label = column.display if column else "the column"
            first = tokens[0]
            yield ctx.finding(
                PG005,
                f"DROP COLUMN '{label}' permanently destroys data and takes an ACCESS EXCLUSIVE lock.",
                line=first.line,
                column=first.column,
            )


def _alter_column_type(ctx: FileContext) -> Iterator[Finding]:
    for statement in _alter_table_statements(ctx):
        tokens = statement.tokens
        for action_pos in _alter_actions(tokens):
            action = tokens[action_pos:]
            if find_word(action, "ALTER") != 0:
                continue
            column_pos = find_word(action, "COLUMN", start=1)
            type_pos = find_word(action, "TYPE", start=max(column_pos, 1))
            if type_pos == -1:
                continue
            column = read_qualified_name(action, column_pos + 1 if column_pos != -1 else 2)
            target = action[type_pos + 1].text if type_pos + 1 < len(action) else "?"
            yield ctx.finding(
                PG007,
                f"ALTER COLUMN '{column.display if column else '?'}' TYPE {target} rewrites and exclusively locks the table.",
                line=action[0].line,
                column=action[0].column,
                suggestion=(
                    "Only widening varchar/numeric is metadata-only; anything else needs the "
                    "new-column + backfill + swap pattern."
                ),
            )


def _concurrently_in_multi_statement_file(ctx: FileContext) -> Iterator[Finding]:
    """Two or more CONCURRENTLY statements in one file break single-transaction runners."""
    if ctx.config.transaction_mode == "per-statement":
        return
    concurrent = [
        statement
        for statement in ctx.statements
        if any(token.matches("CONCURRENTLY") for token in statement.tokens)
    ]
    if len(concurrent) < 2:
        return
    first = concurrent[1].tokens[0]
    if ctx.config.transaction_mode == "per-file":
        runner = ctx.config.runner or "the migration runner"
        detail = f"{runner} runs this file in one transaction, so the second CONCURRENTLY statement aborts"
    else:
        detail = "most migration runners wrap one file in one transaction, so the second CONCURRENTLY statement aborts"
    yield ctx.finding(
        PG008,
        f"{len(concurrent)} CONCURRENTLY statements in one file: {detail}.",
        line=first.line,
        column=first.column,
    )


def _constraint_validation(ctx: FileContext) -> Iterator[Finding]:
    """PG009: only CHECK and FOREIGN KEY need the NOT VALID two-step dance.

    PRIMARY KEY, UNIQUE and EXCLUDE constraints are a different problem: adding
    them to an existing table builds an index and locks it either way, so
    demanding NOT VALID there would be wrong advice.
    """
    for statement in _alter_table_statements(ctx):
        tokens = statement.tokens
        if not any(token.matches("ADD") for token in tokens):
            continue
        is_check = statement.contains("CHECK")
        is_foreign_key = statement.contains("FOREIGN", "KEY")
        if not (is_check or is_foreign_key):
            continue
        if statement.contains("NOT", "VALID"):
            continue
        first = tokens[0]
        kind = "CHECK" if is_check else "FOREIGN KEY"
        yield ctx.finding(
            PG009,
            f"Adding a {kind} constraint without NOT VALID scans and locks the entire table.",
            line=first.line,
            column=first.column,
        )


def _foreign_key_without_index(ctx: FileContext) -> Iterator[Finding]:
    indexed: set[str] = set()
    for statement in ctx.statements:
        if not statement.starts_with("CREATE", "INDEX") and not statement.starts_with(
            "CREATE", "UNIQUE", "INDEX"
        ):
            continue
        column_pos = find_punct(statement.tokens, "(")
        if column_pos == -1:
            continue
        end = skip_parenthesised(statement.tokens, column_pos)
        names = [
            unquote(token.text)
            for token in statement.tokens[column_pos + 1 : end - 1]
            if token.kind in (WORD,)
        ]
        indexed.update(names)

    for statement in ctx.statements:
        tokens = statement.tokens
        if not (statement.starts_with("CREATE", "TABLE") or statement.starts_with("ALTER", "TABLE")):
            continue
        if not statement.contains("REFERENCES"):
            continue
        references_pos = find_word(tokens, "REFERENCES")
        if references_pos == -1:
            continue
        fk_pos = max(
            (index for index, token in enumerate(tokens[:references_pos]) if token.matches("FOREIGN")),
            default=-1,
        )
        if fk_pos != -1:
            open_paren = find_punct(tokens, "(", start=fk_pos)
            close_paren = skip_parenthesised(tokens, open_paren) if open_paren != -1 else -1
            columns = [
                unquote(token.text)
                for token in tokens[open_paren + 1 : close_paren - 1]
                if token.kind == WORD
            ] if open_paren != -1 and close_paren != -1 else []
        else:
            column_pos = find_word(tokens, "COLUMN", start=1)
            column = read_qualified_name(tokens, column_pos + 1 if column_pos != -1 else 2)
            columns = [column.basename] if column else []
        missing = [name for name in columns if name and name not in indexed]
        if not missing:
            continue
        first = tokens[fk_pos if fk_pos != -1 else 0]
        yield ctx.finding(
            PG010,
            f"Foreign key on ({', '.join(missing)}) has no covering index; parent updates will seq-scan the child table.",
            line=first.line,
            column=first.column,
        )


def _alter_type_add_value(ctx: FileContext) -> Iterator[Finding]:
    target = ctx.config.target_version
    for statement in ctx.statements:
        if not statement.starts_with("ALTER", "TYPE"):
            continue
        if not statement.contains("ADD", "VALUE"):
            continue
        first = statement.tokens[0]
        if target < 12:
            yield ctx.finding(
                PG011,
                f"ALTER TYPE ... ADD VALUE cannot run inside a transaction block on PostgreSQL {target}.",
                line=first.line,
                column=first.column,
            )
        else:
            yield ctx.finding(
                PG011,
                (
                    f"On PostgreSQL {target} the new enum value stays unusable until this transaction commits; "
                    "a later statement in the same migration that uses it fails."
                ),
                line=first.line,
                column=first.column,
                severity="warning",
                penalty=10,
            )


def _vacuum_full(ctx: FileContext) -> Iterator[Finding]:
    for statement in ctx.statements:
        if statement.starts_with("VACUUM", "FULL") or statement.verb == "CLUSTER":
            first = statement.tokens[0]
            verb = "VACUUM FULL" if statement.verb == "VACUUM" else "CLUSTER"
            yield ctx.finding(
                PG012,
                f"{verb} takes an ACCESS EXCLUSIVE lock for the whole rewrite and blocks all reads and writes.",
                line=first.line,
                column=first.column,
            )



def _add_column_then_update(ctx: FileContext) -> Iterator[Finding]:
    """PG013: ADD COLUMN and a full-table UPDATE in the same migration."""
    added_column = False
    add_line = 0
    for statement in ctx.statements:
        if statement.starts_with("ALTER", "TABLE") and statement.contains("ADD", "COLUMN"):
            added_column = True
            add_line = statement.tokens[0].line
            continue
        if not added_column:
            continue
        if statement.verb == "UPDATE" and not statement.contains("WHERE"):
            first = statement.tokens[0]
            yield ctx.finding(
                PG013,
                f"Column added at line {add_line} is backfilled by a full-table UPDATE in the same migration.",
                line=first.line,
                column=first.column,
            )
            return


def _create_table_without_pk(ctx: FileContext) -> Iterator[Finding]:
    """PG014: a new table with no PRIMARY KEY (and no UNIQUE that could stand in)."""
    for statement in ctx.statements:
        if not statement.starts_with("CREATE", "TABLE"):
            continue
        if statement.contains("AS", "SELECT"):
            continue
        if statement.contains("PARTITION", "OF"):
            continue
        if statement.contains("PRIMARY", "KEY") or statement.contains("UNIQUE"):
            continue
        # `CREATE TABLE x (LIKE y)` copies the shape, including the primary key.
        if statement.contains("LIKE"):
            continue
        if not any(is_punct(token, "(") for token in statement.tokens):
            continue
        index = 2
        while (
            index < len(statement.tokens)
            and statement.tokens[index].kind == WORD
            and statement.tokens[index].text.upper() in ("IF", "NOT", "EXISTS")
        ):
            index += 1
        name = read_qualified_name(statement.tokens, index)
        label = name.display if name else "<unknown>"
        first = statement.tokens[0]
        yield ctx.finding(
            PG014,
            f"Table '{label}' is created without a PRIMARY KEY.",
            line=first.line,
            column=first.column,
        )


def _not_valid_without_validate(ctx: FileContext) -> Iterator[Finding]:
    """PG015: a NOT VALID constraint with no VALIDATE CONSTRAINT anywhere in the file."""
    validated = any(
        statement.starts_with("ALTER", "TABLE") and statement.contains("VALIDATE", "CONSTRAINT")
        for statement in ctx.statements
    )
    if validated:
        return
    for statement in ctx.statements:
        if not statement.starts_with("ALTER", "TABLE"):
            continue
        if not statement.contains("NOT", "VALID"):
            continue
        first = statement.tokens[0]
        yield ctx.finding(
            PG015,
            "Constraint added as NOT VALID but never validated; existing rows stay unchecked.",
            line=first.line,
            column=first.column,
        )


def check_lock_safety(ctx: FileContext) -> Iterator[Finding]:
    """Run every lock-safety rule against a parsed file."""
    yield from _create_index(ctx)
    yield from _add_column_not_null(ctx)
    yield from _concurrently_in_transaction(ctx)
    yield from _alter_without_lock_timeout(ctx)
    yield from _destructive_ddl(ctx)
    yield from _alter_column_type(ctx)
    yield from _concurrently_in_multi_statement_file(ctx)
    yield from _constraint_validation(ctx)
    yield from _foreign_key_without_index(ctx)
    yield from _alter_type_add_value(ctx)
    yield from _vacuum_full(ctx)
    yield from _add_column_then_update(ctx)
    yield from _create_table_without_pk(ctx)
    yield from _not_valid_without_validate(ctx)
