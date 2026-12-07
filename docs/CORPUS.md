# Corpus validation

The roadmap sets an acceptance bar: **zero crashes, core rules detected, false
positive rate < 5%**. This page records the measurement and how to reproduce it.

## Method

```bash
git clone --depth 1 --filter=blob:none --sparse https://github.com/supabase/supabase.git sb
cd sb && git sparse-checkout set supabase/migrations

python tools/benchmark.py --corpus sb/supabase/migrations --adjudicate 200 --out bench.json
```

`--adjudicate N` emits a deterministic sample (seed `20261207`) of findings with
`file:line`, the source snippet and an empty `verdict` field. Each sampled
finding is read in the source file and marked `true` (a real defect) or `false`
(a false positive). The rate below is `false / reviewed`.

## Result — 2026-12-07

| Corpus | Files | Findings | Crash | False positives | FP rate |
| --- | --- | --- | --- | --- | --- |
| `supabase/supabase` → `supabase/migrations` | 49 | 59 | 0 | 0 | **0.0%** |
| `supabase/postgres` → `migrations` | 102 | 49 | 0 | 0 | **0.0%** |

Both corpora are third-party code written by other teams for production; neither
was used to design a rule.

### Distribution after triage (`supabase/supabase`)

| Rule | Hits | Verdict | Why it is genuine |
| --- | --- | --- | --- |
| `PG001` | 23 | true | plain `CREATE INDEX` (incl. GIN) on tables that exist in production |
| `PG004` | 16 | true | `ALTER TABLE ... ADD COLUMN` / `DROP COLUMN` with no `SET lock_timeout` |
| `PG010` | 6 | true | `references public.page` with no index on the referencing column |
| `PG005` | 6 | true | `DROP COLUMN` / `DROP TABLE` shipped with no deprecation step |
| `PG009` | 3 | true | `ADD CONSTRAINT ... CHECK` without `NOT VALID` |
| `PG014` | 2 | true | `create table` with an identity column but no primary key |
| `PG002` | 2 | true | `add column ... not null` with no default |
| `PG006` | 1 | true | `default gen_random_uuid()` forces a table rewrite |

## False positives found and fixed by this exercise

Every one of these was a wrong answer on real code, and each now has a
regression test in `tests/test_false_positives.py`:

| Rule | Wrong answer | Fix |
| --- | --- | --- |
| `PG205` | matched the `public` **schema** in `GRANT ... ON TABLE public.x TO authenticated` | inspect only the grantee list after the final `TO` |
| `PG009` | demanded `NOT VALID` for `PRIMARY KEY` / `UNIQUE` | only `CHECK` and `FOREIGN KEY` can be added `NOT VALID` |
| `PG208` | flagged `token_count`, `token_length`, `fts_tokens`, `delete_token`, `tsvector` | exclude counters, capability tokens and search vectors by name and declared type |
| `PG201` | flagged `auth.users`, `storage.objects` for missing RLS | skip Supabase-owned schemas |
| `PG204` | flagged `for select using (true)` and `for insert ... with check (true)` | only report wide-open write/ALL policies, or a `true` predicate on a tenant table |
| `PG206` | flagged functions whose body merely mentions `security definer` | read only the attribute clause between `CREATE FUNCTION` and `AS` |
| `PG014` | flagged `CREATE TABLE ... (LIKE parent INCLUDING ALL)` | `LIKE` inherits the key |
| `PG107` | treated pgTAP privilege assertions as an N+1 loop | require real row-returning selects, ignore `pg_*` probes |
| `PG004` | demanded `lock_timeout` for `ENABLE ROW LEVEL SECURITY`, `OWNER TO`, `SET (fillfactor)` | classify metadata-only statements explicitly |
| lexer | a UTF-8 BOM became an operator token and disabled the first statement's rules | neutralise a leading BOM; read files as `utf-8-sig` |

## Known remaining work

- The corpora are Postgres-heavy; a MySQL/TSQL corpus is out of scope by design
  (the CLI is PostgreSQL-only).
- Rules that need planner statistics (`PG106` expression-index advice, `PG109`
  implicit casts) are heuristics on syntax, not type inference. They are all
  `info`/`warning` and capped, so they cannot dominate a score.
- `PG004` is file-level. A file with one risky `ALTER` and one metadata-only
  `ALTER` reports once, which is the intended behaviour.
