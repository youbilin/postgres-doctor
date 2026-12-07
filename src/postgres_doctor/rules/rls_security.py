"""Row level security and multi-tenant safety rules (PG201-PG219)."""

from __future__ import annotations

from collections.abc import Iterator

from postgres_doctor.models import Finding
from postgres_doctor.rules.base import FileContext, RuleMeta
from postgres_doctor.sql.lexer import WORD
from postgres_doctor.sql.util import (
    column_list,
    is_punct,
    is_word,
    read_qualified_name,
    skip_parenthesised,
    unquote,
)

PG201 = RuleMeta(
    id="PG201",
    title="Sensitive table without ENABLE ROW LEVEL SECURITY",
    severity="warning",
    penalty=15,
    category="security",
    summary=(
        "A multi-tenant or user-owned table (users, orders, invoices, ...) created without RLS means one buggy "
        "WHERE clause leaks every tenant's rows."
    ),
    fix="ALTER TABLE ... ENABLE ROW LEVEL SECURITY; then add explicit policies for tenant_id / user_id.",
    max_penalty=45,
)

PG202 = RuleMeta(
    id="PG202",
    title="RLS policy without WITH CHECK on a write policy",
    severity="error",
    penalty=15,
    category="security",
    summary="An INSERT/UPDATE policy with USING but no WITH CHECK lets rows be written into another tenant.",
    fix="Add WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid) to write policies.",
    max_penalty=30,
)

PG203 = RuleMeta(
    id="PG203",
    title="Table owner bypasses RLS",
    severity="warning",
    penalty=10,
    category="security",
    summary="Row level security is not applied to the table owner unless FORCE ROW LEVEL SECURITY is set.",
    fix="ALTER TABLE ... FORCE ROW LEVEL SECURITY; and run the app as a non-owner role.",
    max_penalty=20,
)

PG204 = RuleMeta(
    id="PG204",
    title="Permissive RLS predicate",
    severity="error",
    penalty=20,
    category="security",
    summary="USING (true) / USING (1=1) disables tenant isolation while still looking secure in code review.",
    fix="Replace the predicate with a real tenant/user check.",
    max_penalty=20,
)

PG205 = RuleMeta(
    id="PG205",
    title="Unsafe GRANT to PUBLIC",
    severity="warning",
    penalty=12,
    category="security",
    summary="GRANT ... TO PUBLIC exposes the object to every role, including the anonymous API role.",
    fix="Grant to a named application role and REVOKE from PUBLIC.",
    max_penalty=24,
)

PG206 = RuleMeta(
    id="PG206",
    title="SECURITY DEFINER without a fixed search_path",
    severity="error",
    penalty=18,
    category="security",
    summary=(
        "A SECURITY DEFINER function without SET search_path can be hijacked by an attacker who creates "
        "an object earlier in the search path."
    ),
    fix="Add SET search_path = pg_catalog, public to the function definition.",
    max_penalty=36,
)

PG207 = RuleMeta(
    id="PG207",
    title="Dynamic SQL string concatenation",
    severity="warning",
    penalty=12,
    category="security",
    summary="Building dynamic SQL with || over inputs is a SQL injection vector inside PL/pgSQL.",
    fix="Use format('%I', ident) / quote_literal() / USING parameters, never raw concatenation.",
    max_penalty=24,
)

PG208 = RuleMeta(
    id="PG208",
    title="Unencrypted sensitive column",
    severity="info",
    penalty=6,
    category="security",
    summary="Storing password/token/ssn/pan in a plain column leaks the whole secret set on a single dump.",
    fix="Store a hash (argon2/bcrypt) for passwords and use pgcrypto / KMS encryption for tokens.",
    max_penalty=12,
)

SECURITY_RULES: tuple[RuleMeta, ...] = (PG201, PG202, PG203, PG204, PG205, PG206, PG207, PG208)

SENSITIVE_TABLE_NAMES = frozenset(
    {
        "users",
        "user",
        "accounts",
        "account",
        "tenants",
        "tenant",
        "organizations",
        "organisations",
        "orgs",
        "members",
        "memberships",
        "orders",
        "invoices",
        "payments",
        "transactions",
        "wallet",
        "wallets",
        "messages",
        "conversations",
        "documents",
        "secrets",
        "credentials",
        "sessions",
        "api_keys",
        "personal_data",
        "profiles",
        "customers",
        "employees",
    }
)

SENSITIVE_COLUMN_HINTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "ssn",
    "credit_card",
    "card_number",
    "cvv",
    "api_key",
    "private_key",
)

# Names that already describe a protected representation are not plaintext secrets.
SAFE_COLUMN_SUFFIXES = (
    "_hash",
    "_hashed",
    "_digest",
    "_encrypted",
    "_ciphertext",
    "_masked",
    "_token_id",
    "_fingerprint",
    "_last4",
    "_count",
    "_length",
    "_size",
    "_bytes",
    "_expires_at",
    "_at",
)


def _created_tables(ctx: FileContext) -> Iterator[tuple[str, list[str], int, int]]:
    for statement in ctx.statements:
        if not statement.starts_with("CREATE", "TABLE"):
            continue
        tokens = statement.tokens
        index = 2
        while index < len(tokens) and is_word(tokens[index], "IF", "NOT", "EXISTS"):
            index += 1
        name = read_qualified_name(tokens, index)
        if name is None:
            continue
        paren = index
        while paren < len(tokens) and not is_punct(tokens[paren], "("):
            paren += 1
        columns: list[str] = []
        if paren < len(tokens):
            end = skip_parenthesised(tokens, paren)
            columns, _, _ = column_list(tokens, paren)
            del end
        yield name.display, [unquote(item) for item in columns], tokens[0].line, tokens[0].column


def _rls_enabled_tables(ctx: FileContext) -> set[str]:
    enabled: set[str] = set()
    for statement in ctx.statements:
        if not statement.starts_with("ALTER", "TABLE"):
            continue
        if not statement.contains("ENABLE", "ROW", "LEVEL", "SECURITY"):
            continue
        tokens = statement.tokens
        index = 2
        name = read_qualified_name(tokens, index)
        if name:
            enabled.add(name.display)
    return enabled


_PRESERVED_SCHEMA_PREFIXES = ("auth.", "storage.", "realtime.", "extensions.", "vault.", "pgbouncer.", "supabase_", "graphql")


def _is_preserved_schema(table: str) -> bool:
    """Supabase manages auth/storage/realtime schemas; their tables legitimately have no RLS."""
    lowered = table.lower()
    return lowered.startswith(_PRESERVED_SCHEMA_PREFIXES)


def _rls_missing(ctx: FileContext) -> Iterator[Finding]:
    enabled = _rls_enabled_tables(ctx)
    for name, columns, line, column in _created_tables(ctx):
        if _is_preserved_schema(name):
            continue
        basename = name.split(".")[-1]
        if basename not in SENSITIVE_TABLE_NAMES:
            continue
        if name in enabled or basename in enabled:
            continue
        has_tenant_column = any(item in {"tenant_id", "org_id", "organization_id", "account_id", "user_id"} for item in columns)
        if not has_tenant_column and basename not in {"users", "user", "accounts", "account", "tenants", "tenant"}:
            continue
        yield ctx.finding(
            PG201,
            f"Sensitive table '{name}' is created without ENABLE ROW LEVEL SECURITY; one missing WHERE leaks every tenant.",
            line=line,
            column=column,
        )


def _policy_without_check(ctx: FileContext) -> Iterator[Finding]:
    for statement in ctx.statements:
        if not statement.starts_with("CREATE", "POLICY"):
            continue
        if not any(token.matches("INSERT", "UPDATE", "ALL") for token in statement.tokens):
            continue
        if statement.contains("WITH", "CHECK"):
            continue
        first = statement.tokens[0]
        yield ctx.finding(
            PG202,
            f"Policy '{_policy_name(statement.tokens)}' covers writes but has no WITH CHECK clause.",
            line=first.line,
            column=first.column,
        )


def _policy_name(tokens) -> str:
    depth = 0
    for index, token in enumerate(tokens):
        if is_punct(token, "("):
            depth += 1
        elif is_punct(token, ")"):
            depth -= 1
        elif (
            depth == 0
            and token.kind in (WORD, "qident")
            and index >= 2
            and str(tokens[index - 1].text).upper() == "POLICY"
        ):
            return token.text
    return "?"


def _force_rls(ctx: FileContext) -> Iterator[Finding]:
    enabled = _rls_enabled_tables(ctx)
    forced: set[str] = set()
    for statement in ctx.statements:
        if statement.starts_with("ALTER", "TABLE") and statement.contains("FORCE", "ROW", "LEVEL", "SECURITY"):
            name = read_qualified_name(statement.tokens, 2)
            if name:
                forced.add(name.display)
    for table in sorted(enabled - forced):
        needle = table.split(".")[-1]
        if needle not in SENSITIVE_TABLE_NAMES:
            continue
        line = 1
        column = 1
        for statement in ctx.statements:
            if statement.starts_with("ALTER", "TABLE") and statement.contains("ENABLE", "ROW", "LEVEL", "SECURITY"):
                name = read_qualified_name(statement.tokens, 2)
                if name and name.display == table:
                    line = statement.tokens[0].line
                    column = statement.tokens[0].column
                    break
        yield ctx.finding(
            PG203,
            f"'{table}' enables RLS but not FORCE ROW LEVEL SECURITY: the table owner still bypasses every policy.",
            line=line,
            column=column,
        )


def _permissive_predicate(ctx: FileContext) -> Iterator[Finding]:
    """PG204: USING (true) only matters when the policy can write or leaks tenant rows.

    Supabase and most public-read schemas deliberately use
    ``for select using (true)`` on catalogue tables. Flagging that as an error
    made the tool cry wolf on 13 of 49 real migrations, so a SELECT-only policy
    on a table without a tenant/user column is not reported at all.
    """
    for statement in ctx.statements:
        if not statement.starts_with("CREATE", "POLICY"):
            continue
        tokens = statement.tokens
        words = statement.words

        action_words = set(words[3:])
        covers_write = bool(action_words & {"ALL", "INSERT", "UPDATE", "DELETE"})
        is_select_only = "SELECT" in action_words and not covers_write
        # A public INSERT policy with `with check (true)` lets anonymous users add
        # rows (spam risk) but leaks nothing and cannot modify other rows. That is
        # an intentional shape for feedback/contact tables, not an isolation bug.
        is_insert_only = "INSERT" in action_words and not (action_words & {"ALL", "UPDATE", "DELETE", "SELECT"})

        table = _policy_table(tokens)
        tenant_scoped = _has_tenant_column(ctx, table)

        for index, token in enumerate(tokens):
            if not is_word(token, "USING") and not is_word(token, "CHECK"):
                continue
            if index + 1 >= len(tokens) or not is_punct(tokens[index + 1], "("):
                continue
            end = skip_parenthesised(tokens, index + 1)
            inner = tokens[index + 2 : end - 1]
            text = " ".join(tok.text.upper() for tok in inner)
            always_true = text in {"TRUE", "1 = 1", "1=1"} or (
                bool(inner) and inner[0].kind == WORD and inner[0].text.upper() == "TRUE"
            )
            if not always_true:
                continue
            if is_select_only and not tenant_scoped:
                continue
            if is_insert_only and is_word(token, "CHECK"):
                continue
            yield ctx.finding(
                PG204,
                "RLS predicate is always true, so the policy provides no isolation.",
                line=token.line,
                column=token.column,
                severity="error" if covers_write else "warning",
                penalty=PG204.penalty if covers_write else 8,
            )


def _policy_table(tokens: list) -> str:
    """Table name following the ON keyword of a CREATE POLICY statement."""
    for index, token in enumerate(tokens):
        if token.kind == WORD and token.text.upper() == "ON" and index + 1 < len(tokens):
            name = read_qualified_name(tokens, index + 1)
            if name:
                return name.display
    return ""


def _has_tenant_column(ctx: FileContext, table: str) -> bool:
    if not table:
        return False
    needle = table.split(".")[-1]
    for name, columns, _line, _column in _created_tables(ctx):
        if name == table or name.split(".")[-1] == needle:
            return any(
                column in {"tenant_id", "org_id", "organization_id", "account_id", "user_id", "owner_id"}
                for column in columns
            )
    return False


def _grant_public(ctx: FileContext) -> Iterator[Finding]:
    """PG205: only `TO PUBLIC` is a problem; `ON TABLE public.x TO authenticated` is fine.

    The public *schema* appears in almost every Supabase migration, so a bare word
    search for PUBLIC produced a false positive on every `GRANT ... ON TABLE
    public.x TO authenticated` line. The role must follow the TO keyword.
    """
    for statement in ctx.statements:
        if statement.verb != "GRANT":
            continue
        tokens = statement.tokens
        role_positions = [
            index
            for index, token in enumerate(tokens)
            if token.kind == WORD and token.text.upper() == "TO"
        ]
        if not role_positions:
            continue
        # The last TO introduces the grantee list.
        start = role_positions[-1]
        grantees = [
            unquote(token.text).upper()
            for token in tokens[start + 1 :]
            if token.kind in (WORD, "qident")
        ]
        if "PUBLIC" not in grantees:
            continue
        first = tokens[0]
        yield ctx.finding(
            PG205,
            "GRANT ... TO PUBLIC exposes the object to every role, including the anonymous API role.",
            line=first.line,
            column=first.column,
        )


def _security_definer(ctx: FileContext) -> Iterator[Finding]:
    """PG206: SECURITY DEFINER without SET search_path.

    Only the header between CREATE FUNCTION and AS matters. Scanning the whole
    statement (including the body and any later text) produced a false positive
    on every migration that touches unrelated statements, so the search is
    bounded to the attribute clause.
    """
    for statement in ctx.statements:
        if statement.verb != "CREATE":
            continue
        tokens = statement.tokens
        if not any(token.matches("FUNCTION", "PROCEDURE") for token in tokens):
            continue
        as_index = next(
            (index for index, token in enumerate(tokens) if token.kind == WORD and token.text.upper() == "AS"),
            len(tokens),
        )
        header = tokens[:as_index]
        header_words = [token.text.upper() for token in header if token.kind == WORD]
        if not all(word in header_words for word in ("SECURITY", "DEFINER")):
            continue
        if "SET" in header_words and "SEARCH_PATH" in header_words:
            continue
        first = tokens[0]
        yield ctx.finding(
            PG206,
            "SECURITY DEFINER function without SET search_path can be hijacked by a shadowing object.",
            line=first.line,
            column=first.column,
        )


def _dynamic_sql_concat(ctx: FileContext) -> Iterator[Finding]:
    tokens = ctx.tokens
    for index, token in enumerate(tokens):
        if not is_word(token, "EXECUTE"):
            continue
        window = tokens[index + 1 : index + 24]
        if any(tok.kind == "op" and tok.text == "||" for tok in window):
            yield ctx.finding(
                PG207,
                "EXECUTE builds SQL with || concatenation, which is an injection vector inside PL/pgSQL.",
                line=token.line,
                column=token.column,
            )
            continue
        if any(tok.kind == "word" and tok.text.upper() == "FORMAT" for tok in window):
            continue
        if window and window[0].kind == "word" and window[0].text.upper() == "FORMAT":
            continue


def _column_types(ctx: FileContext, table: str) -> dict[str, str]:
    """Map column name -> declared type for one CREATE TABLE statement."""
    types: dict[str, str] = {}
    needle = table.split(".")[-1]
    for statement in ctx.statements:
        if not statement.starts_with("CREATE", "TABLE"):
            continue
        tokens = statement.tokens
        index = 2
        name = read_qualified_name(tokens, index)
        if name is None or (name.display != table and name.basename != needle):
            continue
        paren = next((i for i, tok in enumerate(tokens) if is_punct(tok, "(")), None)
        if paren is None:
            continue
        end = skip_parenthesised(tokens, paren)
        current: str | None = None
        depth = 0
        for token in tokens[paren + 1 : end - 1]:
            if is_punct(token, "("):
                depth += 1
            elif is_punct(token, ")"):
                depth = max(0, depth - 1)
            if depth == 0 and is_punct(token, ","):
                current = None
                continue
            if current is None and token.kind in (WORD, "qident"):
                current = unquote(token.text)
                continue
            if current and current not in types and token.kind == WORD:
                types[current] = token.text.lower()
        break
    return types


_NON_SECRET_TYPES = frozenset({"tsvector", "tsquery", "vector", "jsonb", "json"})


def _sensitive_columns(ctx: FileContext) -> Iterator[Finding]:
    for name, columns, line, column in _created_tables(ctx):
        if _is_preserved_schema(name):
            continue
        types = _column_types(ctx, name)
        hits = [
            item
            for item in columns
            if any(hint in item.lower() for hint in SENSITIVE_COLUMN_HINTS)
            and not any(item.lower().endswith(suffix) for suffix in SAFE_COLUMN_SUFFIXES)
            and item.lower()
            not in {
                "fts_tokens",
                "title_tokens",
                "content_tokens",
                "search_tokens",
                "delete_token",
                "reset_token_id",
            }
            and not item.lower().endswith("_token_id")
            and types.get(item, "") not in _NON_SECRET_TYPES
        ]
        if not hits:
            continue
        yield ctx.finding(
            PG208,
            f"Table '{name}' stores sensitive column(s) {', '.join(hits)} in plain text.",
            line=line,
            column=column,
        )


def check_rls_security(ctx: FileContext) -> Iterator[Finding]:
    """Run every row-level-security and hardening rule against a parsed file."""
    yield from _rls_missing(ctx)
    yield from _policy_without_check(ctx)
    yield from _force_rls(ctx)
    yield from _permissive_predicate(ctx)
    yield from _grant_public(ctx)
    yield from _security_definer(ctx)
    yield from _dynamic_sql_concat(ctx)
    yield from _sensitive_columns(ctx)
