---
name: postgres-doctor
description: Deterministic PostgreSQL migration and SQL health check closed loop for coding agents. Use before committing any migration or raw SQL, when a migration touches a large table, or when a PR needs a 0-100 database health gate.
---

# Postgres Doctor Skill

You are working in a repository that writes PostgreSQL migrations and raw SQL.
Before you finish a task that adds or edits `.sql` files, run the deterministic
doctor and fix **only** what it reports.

## Contract

- The tool is offline and deterministic. It never connects to a database and
  never runs your SQL.
- It prints a 0–100 health score. Below `--min-score` (default 80) it exits 1.
- Findings carry `rule_id`, `file`, `line`, `column`, `message`, `suggestion`.
- **Applied migrations are immutable.** Never rewrite an old, already-shipped
  migration to silence a finding. Add a new migration instead, or annotate the
  old file only if the project explicitly allows it.

## Loop

1. **Baseline**

   ```bash
   postgres-doctor scan . --format json --output .pgdoctor-report.json
   postgres-doctor scan . --diff origin/main      # PR scope: only changed files
   ```

2. **Triage** — read `.pgdoctor-report.json`:

   ```bash
   postgres-doctor scan . --format json | jq -r '.findings[] | "\(.rule_id) \(.file):\(.line) \(.message)"'
   ```

   Fix `severity == "error"` first, then `"warning"`. Leave `"info"` alone
   unless the user asked for a cleanup pass.

3. **Fix one finding at a time.** Only edit the reported line and its immediate
   statement. Do not reformat, reorder, or re-indent unrelated SQL.

   | Rule | Minimal correct fix |
   | --- | --- |
   | `PG001` | `CREATE INDEX CONCURRENTLY ...`, alone in a non-transactional migration |
   | `PG002` | add nullable column → backfill → `SET NOT NULL` after a `NOT VALID` check |
   | `PG003` | move the `CONCURRENTLY` statement out of `BEGIN ... COMMIT` |
   | `PG004` | prepend `SET lock_timeout = '3s';` |
   | `PG005` | replace with a deprecation step, or require explicit user sign-off |
   | `PG006` | constant `DEFAULT` + batch backfill, or a trigger |
   | `PG007` | new column + dual write + backfill + swap |
   | `PG008` | one `CONCURRENTLY` statement per migration file |
   | `PG009` | `ADD CONSTRAINT ... NOT VALID;` then `VALIDATE CONSTRAINT` |
   | `PG010` | `CREATE INDEX CONCURRENTLY` on the referencing column first |
   | `PG011` | own non-transactional migration, use the value in a later one |
   | `PG012` | drop `VACUUM FULL`/`CLUSTER` from the migration |
   | `PG101` | list the columns explicitly |
   | `PG102` | add a `WHERE` clause, or batch the rewrite |
   | `PG103` | `pg_trgm` GIN index, or a search column |
   | `PG104` | add `LIMIT` |
   | `PG105` | `NOT EXISTS (...)` |
   | `PG106` | range predicate or expression index |
   | `PG107` | one set-based query |
   | `PG108` | explicit `JOIN ... ON` |
   | `PG109` | align column types |
   | `PG110` | fix the join cardinality |
   | `PG201` | `ENABLE ROW LEVEL SECURITY` + policies |
   | `PG202` | add `WITH CHECK (...)` |
   | `PG203` | `FORCE ROW LEVEL SECURITY` + non-owner app role |
   | `PG204` | replace `USING (true)` with a real tenant predicate |
   | `PG205` | grant to a named role |
   | `PG206` | `SET search_path = pg_catalog, public` |
   | `PG207` | `format('%I', ...)` / parameters |
   | `PG208` | hash or encrypt the column |

4. **Re-verify**

   ```bash
   postgres-doctor scan . --min-score 80
   ```

   Repeat until exit code 0. Never edit `.pgdoctor.toml` to lower `min_score`,
   and never add a rule to `ignore_rules`, just to make the gate pass — say what
   remains and let the user decide.

5. **Report** the before/after score and the rules you resolved, in one short
   table. Do not paste the whole JSON report.

## Boundaries

- Do not touch files the report did not name.
- Do not "modernise" SQL, rename columns, or change types while fixing a lock
  bug.
- Do not create a second migration that duplicates an existing one just to get a
  better score.
- If a finding is a genuine false positive, say so, quote the statement, and
  propose an `ignore_rules` entry instead of silently working around it.
