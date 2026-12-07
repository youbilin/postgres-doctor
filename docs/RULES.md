# Rules reference

postgres-doctor ships **33 deterministic rules**. Every rule id is stable; `postgres-doctor explain <ID>` prints the same text.

Penalties are applied per file with diminishing returns (1st and 2nd hit full, 3rd 50%, 4th 25%, then 10%) and capped per rule per file, so one noisy pattern cannot zero the score.

## Lock safety and migration safety

These are the rules that prevent a migration from taking an `ACCESS EXCLUSIVE`/`SHARE` lock on a production table.

| ID | Severity | Penalty | Cap/file | Rule |
| --- | --- | --- | --- | --- |
| `PG001` | error | -20 | -20 | CREATE INDEX without CONCURRENTLY |
| `PG002` | error | -20 | -40 | ADD COLUMN NOT NULL without a safe default |
| `PG003` | error | -20 | -20 | CONCURRENTLY inside a transaction block |
| `PG004` | warning | -12 | -12 | ALTER TABLE without lock_timeout |
| `PG005` | error | -25 | -50 | Destructive DDL |
| `PG006` | error | -20 | -40 | Non-constant column DEFAULT |
| `PG007` | warning | -15 | -30 | Rewriting ALTER COLUMN TYPE |
| `PG008` | warning | -10 | -10 | Several CONCURRENTLY builds in one migration |
| `PG009` | warning | -12 | -24 | VALIDATE CONSTRAINT without NOT VALID |
| `PG010` | warning | -10 | -20 | Foreign key without an index |
| `PG011` | error | -15 | -15 | Unsafe ALTER TYPE ... ADD VALUE |
| `PG012` | error | -20 | -20 | VACUUM FULL / CLUSTER on a live table |
| `PG013` | info | -6 | -12 | ADD COLUMN followed by an UPDATE in one migration |
| `PG014` | warning | -10 | -20 | CREATE TABLE without a primary key |
| `PG015` | info | -5 | -5 | VALIDATE CONSTRAINT missing after NOT VALID |

### `PG001` — CREATE INDEX without CONCURRENTLY

**Severity** `error` · **Penalty** -20 (cap -20 per file)

**Why** — A plain CREATE INDEX takes a SHARE lock and blocks every write to the table for the whole build.

**Fix** — Use CREATE INDEX CONCURRENTLY outside a transaction block; on huge tables run it in a separate migration.

### `PG002` — ADD COLUMN NOT NULL without a safe default

**Severity** `error` · **Penalty** -20 (cap -40 per file)

**Why** — ALTER TABLE ... ADD COLUMN ... NOT NULL without a constant DEFAULT fails on non-empty tables, or rewrites the whole table on PostgreSQL 10 and earlier.

**Fix** — Add the column nullable with a constant DEFAULT, backfill in batches, then SET NOT NULL after a validating CHECK constraint.

### `PG003` — CONCURRENTLY inside a transaction block

**Severity** `error` · **Penalty** -20 (cap -20 per file)

**Why** — CREATE/DROP INDEX CONCURRENTLY and REINDEX CONCURRENTLY cannot run inside BEGIN ... COMMIT.

**Fix** — Move the CONCURRENTLY statement out of the explicit transaction block.

### `PG004` — ALTER TABLE without lock_timeout

**Severity** `warning` · **Penalty** -12 (cap -12 per file)

**Why** — An ALTER TABLE without a preceding SET lock_timeout can queue behind a long query and then block every later query on the table.

**Fix** — Prepend SET lock_timeout = '3s'; SET statement_timeout = '0'; to the migration.

### `PG005` — Destructive DDL

**Severity** `error` · **Penalty** -25 (cap -50 per file)

**Why** — DROP TABLE / DROP COLUMN / TRUNCATE permanently destroys data and takes an ACCESS EXCLUSIVE lock.

**Fix** — Ship a deprecating release first, or gate the statement behind an explicit, reversible data migration.

### `PG006` — Non-constant column DEFAULT

**Severity** `error` · **Penalty** -20 (cap -40 per file)

**Why** — A non-constant DEFAULT (now(), random(), gen_random_uuid(), a subquery) forces a full table rewrite on every PostgreSQL version.

**Fix** — Backfill the column in batches, then set a constant DEFAULT, or use a trigger / generated column.

### `PG007` — Rewriting ALTER COLUMN TYPE

**Severity** `warning` · **Penalty** -15 (cap -30 per file)

**Why** — ALTER COLUMN TYPE rewrites and exclusively locks the table unless the cast is binary coercible or the type size is only widened (PG 9.2+).

**Fix** — Create a new column, dual write, backfill in batches, then swap and drop the old column.

### `PG008` — Several CONCURRENTLY builds in one migration

**Severity** `warning` · **Penalty** -10 (cap -10 per file)

**Why** — Migration runners (Rails, Alembic, Supabase, Flyway) wrap a whole file in one transaction. A second CONCURRENTLY statement in the same file fails with 'CREATE INDEX CONCURRENTLY cannot run inside a transaction block' even when each statement looks correct.

**Fix** — Ship one CONCURRENTLY statement per migration file, or mark the file non-transactional.

### `PG009` — VALIDATE CONSTRAINT without NOT VALID

**Severity** `warning` · **Penalty** -12 (cap -24 per file)

**Why** — Adding a CHECK or FOREIGN KEY constraint without NOT VALID scans and locks the whole table.

**Fix** — ADD CONSTRAINT ... NOT VALID, then VALIDATE CONSTRAINT in a second, cheap statement.

### `PG010` — Foreign key without an index

**Severity** `warning` · **Penalty** -10 (cap -20 per file)

**Why** — A foreign key without an index on the referencing column makes every parent DELETE/UPDATE scan the child table, and locks propagate to the child.

**Fix** — Add CREATE INDEX CONCURRENTLY on the referencing column before creating the constraint.

### `PG011` — Unsafe ALTER TYPE ... ADD VALUE

**Severity** `error` · **Penalty** -15 (cap -15 per file)

**Why** — Before PostgreSQL 12 ALTER TYPE ... ADD VALUE cannot run inside a transaction block at all; on 12+ it can, but the new value stays unusable until the transaction commits, so a later statement in the same migration that compares against it fails.

**Fix** — Run the enum change in its own migration, then use the new value in a later one.

### `PG012` — VACUUM FULL / CLUSTER on a live table

**Severity** `error` · **Penalty** -20 (cap -20 per file)

**Why** — VACUUM FULL and CLUSTER take an ACCESS EXCLUSIVE lock for the entire rewrite.

**Fix** — Use pg_repack, or schedule during a maintenance window with a monitored lock_timeout.

### `PG013` — ADD COLUMN followed by an UPDATE in one migration

**Severity** `info` · **Penalty** -6 (cap -12 per file)

**Why** — Adding a column and immediately updating every row in the same migration rewrites the table twice under two exclusive locks, and the UPDATE runs inside the DDL transaction.

**Fix** — Ship the column, then backfill in batches from a job or a separate migration.

### `PG014` — CREATE TABLE without a primary key

**Severity** `warning` · **Penalty** -10 (cap -20 per file)

**Why** — A table without a primary key cannot be logically replicated, blocks most UPDATE/DELETE write paths efficiently, and makes row-level security policies ambiguous.

**Fix** — Declare an explicit PRIMARY KEY (prefer a natural key or a generated uuid/bigint identity).

### `PG015` — VALIDATE CONSTRAINT missing after NOT VALID

**Severity** `info` · **Penalty** -5 (cap -5 per file)

**Why** — A constraint added with NOT VALID is never enforced for existing rows until VALIDATE CONSTRAINT runs, so the data can drift while the schema claims to be validated.

**Fix** — Add a follow-up migration that runs ALTER TABLE ... VALIDATE CONSTRAINT.

## Query and index hygiene

Rules that keep queries able to use indexes and predictable under load.

| ID | Severity | Penalty | Cap/file | Rule |
| --- | --- | --- | --- | --- |
| `PG101` | warning | -8 | -24 | SELECT * in production SQL |
| `PG102` | error | -25 | -50 | UPDATE or DELETE without WHERE |
| `PG103` | warning | -8 | -24 | Leading wildcard LIKE |
| `PG104` | info | -5 | -10 | ORDER BY without LIMIT |
| `PG105` | warning | -8 | -16 | NOT IN with a subquery |
| `PG106` | warning | -8 | -24 | Function on an indexed column in WHERE |
| `PG107` | info | -5 | -10 | Cardinality N+1 loop in SQL |
| `PG108` | warning | -12 | -24 | Cartesian JOIN without a predicate |
| `PG109` | info | -5 | -10 | Implicit type cast in a JOIN/USING |
| `PG110` | info | -4 | -8 | DISTINCT used to mask a fan-out |

### `PG101` — SELECT * in production SQL

**Severity** `warning` · **Penalty** -8 (cap -24 per file)

**Why** — SELECT * breaks covering indexes, transfers unused bytes and silently changes shape when a column is added.

**Fix** — List only the columns the caller needs.

### `PG102` — UPDATE or DELETE without WHERE

**Severity** `error` · **Penalty** -25 (cap -50 per file)

**Why** — An UPDATE/DELETE with no WHERE clause rewrites or deletes every row in the table.

**Fix** — Add a WHERE clause; if a full rewrite is intended, do it in explicit batches.

### `PG103` — Leading wildcard LIKE

**Severity** `warning` · **Penalty** -8 (cap -24 per file)

**Why** — LIKE '%term' cannot use a B-tree index and degrades to a sequential scan on large tables.

**Fix** — Use a trigram index (pg_trgm GIN) or a dedicated full-text/search column.

### `PG104` — ORDER BY without LIMIT

**Severity** `info` · **Penalty** -5 (cap -10 per file)

**Why** — An unbounded ORDER BY forces a full sort and can spill to disk.

**Fix** — Add LIMIT/OFFSET, or make sure a matching index exists.

### `PG105` — NOT IN with a subquery

**Severity** `warning` · **Penalty** -8 (cap -16 per file)

**Why** — NOT IN (subquery) returns no rows when the subquery yields NULL and is usually the slowest plan.

**Fix** — Rewrite as NOT EXISTS (SELECT 1 ...) or add NOT NULL filters.

### `PG106` — Function on an indexed column in WHERE

**Severity** `warning` · **Penalty** -8 (cap -24 per file)

**Why** — WHERE date(created_at) = ... or lower(email) = ... makes a plain B-tree index unusable.

**Fix** — Rewrite as a range predicate, or add an expression index matching the function.

### `PG107` — Cardinality N+1 loop in SQL

**Severity** `info` · **Penalty** -5 (cap -10 per file)

**Why** — Repeating a single-row SELECT per value scales linearly with rows and saturates the connection pool.

**Fix** — Rewrite as one set-based query with IN (...) or a JOIN / lateral join.

### `PG108` — Cartesian JOIN without a predicate

**Severity** `warning` · **Penalty** -12 (cap -24 per file)

**Why** — A comma-join with no join predicate produces a cross product that explodes in row count.

**Fix** — Use explicit JOIN ... ON, or add the missing join predicate.

### `PG109` — Implicit type cast in a JOIN/USING

**Severity** `info` · **Penalty** -5 (cap -10 per file)

**Why** — Joining columns of different types (text = uuid/bigint) prevents index usage and can error at runtime.

**Fix** — Use matching column types and explicit casts on the constant side only.

### `PG110` — DISTINCT used to mask a fan-out

**Severity** `info` · **Penalty** -4 (cap -8 per file)

**Why** — SELECT DISTINCT over a join usually hides a duplicate-row bug and adds a mandatory sort.

**Fix** — Fix the join cardinality, or GROUP BY the true key.

## Row level security and hardening

Rules that keep a multi-tenant database actually multi-tenant.

| ID | Severity | Penalty | Cap/file | Rule |
| --- | --- | --- | --- | --- |
| `PG201` | warning | -15 | -45 | Sensitive table without ENABLE ROW LEVEL SECURITY |
| `PG202` | error | -15 | -30 | RLS policy without WITH CHECK on a write policy |
| `PG203` | warning | -10 | -20 | Table owner bypasses RLS |
| `PG204` | error | -20 | -20 | Permissive RLS predicate |
| `PG205` | warning | -12 | -24 | Unsafe GRANT to PUBLIC |
| `PG206` | error | -18 | -36 | SECURITY DEFINER without a fixed search_path |
| `PG207` | warning | -12 | -24 | Dynamic SQL string concatenation |
| `PG208` | info | -6 | -12 | Unencrypted sensitive column |

### `PG201` — Sensitive table without ENABLE ROW LEVEL SECURITY

**Severity** `warning` · **Penalty** -15 (cap -45 per file)

**Why** — A multi-tenant or user-owned table (users, orders, invoices, ...) created without RLS means one buggy WHERE clause leaks every tenant's rows.

**Fix** — ALTER TABLE ... ENABLE ROW LEVEL SECURITY; then add explicit policies for tenant_id / user_id.

### `PG202` — RLS policy without WITH CHECK on a write policy

**Severity** `error` · **Penalty** -15 (cap -30 per file)

**Why** — An INSERT/UPDATE policy with USING but no WITH CHECK lets rows be written into another tenant.

**Fix** — Add WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid) to write policies.

### `PG203` — Table owner bypasses RLS

**Severity** `warning` · **Penalty** -10 (cap -20 per file)

**Why** — Row level security is not applied to the table owner unless FORCE ROW LEVEL SECURITY is set.

**Fix** — ALTER TABLE ... FORCE ROW LEVEL SECURITY; and run the app as a non-owner role.

### `PG204` — Permissive RLS predicate

**Severity** `error` · **Penalty** -20 (cap -20 per file)

**Why** — USING (true) / USING (1=1) disables tenant isolation while still looking secure in code review.

**Fix** — Replace the predicate with a real tenant/user check.

### `PG205` — Unsafe GRANT to PUBLIC

**Severity** `warning` · **Penalty** -12 (cap -24 per file)

**Why** — GRANT ... TO PUBLIC exposes the object to every role, including the anonymous API role.

**Fix** — Grant to a named application role and REVOKE from PUBLIC.

### `PG206` — SECURITY DEFINER without a fixed search_path

**Severity** `error` · **Penalty** -18 (cap -36 per file)

**Why** — A SECURITY DEFINER function without SET search_path can be hijacked by an attacker who creates an object earlier in the search path.

**Fix** — Add SET search_path = pg_catalog, public to the function definition.

### `PG207` — Dynamic SQL string concatenation

**Severity** `warning` · **Penalty** -12 (cap -24 per file)

**Why** — Building dynamic SQL with || over inputs is a SQL injection vector inside PL/pgSQL.

**Fix** — Use format('%I', ident) / quote_literal() / USING parameters, never raw concatenation.

### `PG208` — Unencrypted sensitive column

**Severity** `info` · **Penalty** -6 (cap -12 per file)

**Why** — Storing password/token/ssn/pan in a plain column leaks the whole secret set on a single dump.

**Fix** — Store a hash (argon2/bcrypt) for passwords and use pgcrypto / KMS encryption for tokens.
