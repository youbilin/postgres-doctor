# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `PG013` ADD COLUMN followed by a full-table UPDATE in the same migration.
- `PG014` CREATE TABLE without a PRIMARY KEY.
- `PG015` NOT VALID constraint with no VALIDATE CONSTRAINT.
- `PG008` now consults the detected migration runner (`runners.py`) instead of
  guessing the transaction boundary.
- `explain-finding FILE:LINE[:RULE]` traces one finding back to its token stream.
- `tools/generate_rules_doc.py` plus `tests/test_docs.py` keep README, docs and
  CHANGELOG aligned with the rule registry.

- `tools/benchmark.py`: reproducible corpus harness with `--self-test` (CI),
  `--corpus` and deterministic `--adjudicate` sampling.
- `runners.py`: migration runner detection (Flyway, Prisma, Supabase, Rails,
  Alembic, goose, dbmate, Sqitch, Liquibase) so `PG008` reflects the real
  transaction boundary.
- `.pgdoctor.toml` at the repository root, so the project scans itself with the
  configuration it ships and `tests/test_config.py` (8 tests) proves that file
  loads, matches the defaults and silences no rule.
- Ruff-clean tree, linted in CI.

### Fixed

- Ten false positives found on 151 real migration files, each with a regression
  test: `PG205` (public schema vs PUBLIC role), `PG009` (PRIMARY KEY/UNIQUE),
  `PG208` (counters, search vectors, capability tokens), `PG201`/`PG208`
  (Supabase-owned schemas), `PG204` (public read/insert policies), `PG206`
  (function attribute clause), `PG014` (`LIKE parent`), `PG107` (pgTAP
  assertions), `PG004` (metadata-only ALTER).
- A UTF-8 BOM no longer disables the first statement's rules.
- `--quiet` no longer writes a summary line into a `--output` JSON file.
- `--diff` no longer degrades to `HEAD~1` when `origin/<base>` is missing, and
  `changed_sql_under` resolves both sides before the containment check.
- The GitHub Action renders the PR comment even when the gate fails, and reads
  the CLI exit code from a step output instead of an unavailable `$GITHUB_OUTPUT`.

## [0.2.0] — 2026-12-07

### Added

- **Real SQL front end, zero dependencies**: a PostgreSQL-aware tokenizer
  (`sql/lexer.py`) covering line comments, nested block comments, doubled-quote
  strings, `E'...'` escape strings, dollar-quoted bodies (`$$` / `$tag$`),
  quoted identifiers, positional parameters and multi-character operators, plus
  a statement splitter (`sql/statements.py`) that tracks explicit transaction
  blocks. Regex false positives on commented-out or string-embedded DDL are gone.
- **30 rules across three domains**:
  - lock safety `PG001`–`PG012` (missing `CONCURRENTLY`, unsafe `NOT NULL`,
    `CONCURRENTLY` in a transaction, missing `lock_timeout`, destructive DDL,
    volatile defaults, rewriting `ALTER COLUMN TYPE`, multiple `CONCURRENTLY`
    per file, unvalidated constraints, unindexed foreign keys, `ALTER TYPE ADD
    VALUE`, `VACUUM FULL`/`CLUSTER`).
  - query hygiene `PG101`–`PG110` (`SELECT *`, unqualified `UPDATE`/`DELETE`,
    leading-wildcard `LIKE`, `ORDER BY` without `LIMIT`, `NOT IN` subqueries,
    functions on indexed columns, N+1 loops, cartesian joins, implicit casts,
    `DISTINCT` fan-out).
  - security `PG201`–`PG208` (missing RLS, write policies without `WITH CHECK`,
    missing `FORCE ROW LEVEL SECURITY`, `USING (true)` policies, `GRANT ... TO
    PUBLIC`, `SECURITY DEFINER` without `search_path`, `EXECUTE` string
    concatenation, plaintext secret columns).
- **Deterministic scoring engine** (`scoring.py`) with per-rule penalties,
  diminishing returns on repeated hits and per-rule caps, so one noisy pattern
  cannot flatten the whole score.
- **Multi-format reporting** (`report.py`): terminal text with grade badge and
  score bar, JSON, Markdown PR comment, SARIF 2.1.0, and raw GitHub workflow
  annotations.
- **`--diff [base]` PR gate** (`gitdiff.py`): only SQL files changed since the
  merge base are scored, including untracked files, so immutable legacy
  migrations never block new work.
- **Configuration** (`.pgdoctor.toml`, `config.py`): `min_score`,
  `target_version`, `diff_base`, `fail_on_warning`, `ignore_rules`,
  `only_rules`, `ignore_paths`, `include`/`exclude`, with `PG_DOCTOR_*`
  environment overrides and upward discovery from the scan target.
- **ORM-aware discovery** (`discovery.py`): Prisma, Drizzle, Supabase, Alembic,
  Flyway, Rails, Liquibase layouts, dependency directories pruned, 4 MB file
  ceiling, no symlink traversal.
- **New CLI subcommands**: `rules`, `explain <id>`, `init`, `version`, plus
  `--only`, `--ignore`, `--quiet`, `--output`, `--no-color`, `--list-orm`.
- **Composite GitHub Action** (`action.yml`) that installs the tool, gates the
  PR, annotates findings, updates a single sticky PR comment and uploads the
  JSON report as an artifact.
- **63 unit tests** including a per-rule golden corpus that asserts every rule
  fires on its unsafe fixture and stops firing on its fixed twin.

### Changed

- Finding model gained `column`, `title` and `snippet`; reports gained per-file
  scores, letter grades, severity counts and skipped-file tracking.
- `scan_path` now reads `.pgdoctor.toml` automatically and accepts a `Config`.

## [0.1.0] — 2026-12-06

### Added

- Initial scaffold: package layout, 4 regex-based seed rules (`PG001`, `PG002`,
  `PG101`, `PG201`), argparse CLI with `scan --format/--min-score`, README,
  ROADMAP, architecture and privacy docs, agent skill specification.
