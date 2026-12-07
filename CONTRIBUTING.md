# Contributing to postgres-doctor

Thanks for helping. This project optimises for **one thing**: a finding must be
correct. A tool that cries wolf gets disabled in a week, so the bar for a new
rule is a positive fixture, a negative twin, and an explanation a DBA would sign.

## Ground rules

1. **No regex over raw SQL.** Rules consume `FileContext` (`tokens`, `statements`,
   `lines`). If you catch yourself reaching for `re.search` on file text, the
   lexer needs a feature instead — open that change separately.
2. **Never mutate history.** The scanner reads files; it must not rewrite them.
   Autofix belongs in a future, opt-in command.
3. **Determinism.** Same input, same score, same order, on Linux, macOS and
   Windows. No wall-clock, no randomness, no network.
4. **Zero runtime dependencies.** `dependencies = []` stays empty; heavier
   backends live behind optional extras.
5. **Offline.** Nothing in `src/` may import an HTTP client.

## Setup

```bash
python -m pip install -e .
python -m unittest discover -s tests -t .      # must be green before you push
postgres-doctor scan tests/fixtures/safe --min-score 100
postgres-doctor scan tests/fixtures/unsafe --min-score 90   # expected to fail
```

## Adding a rule

1. **Pick an id** from the correct block: `PG001`–`PG099` lock/migration,
   `PG101`–`PG199` query/index, `PG201`–`PG299` security. Ids are permanent; never
   reuse one.
2. **Declare `RuleMeta`** in the matching `src/postgres_doctor/rules/*.py`:
   `title`, `severity`, `penalty`, `category`, `summary` (why it matters),
   `fix` (what to do instead), optional `max_penalty` (per-file cap).
3. **Write the check** as a generator that yields `ctx.finding(...)`. Anchor the
   finding to the most specific token you can — `line` and `column` are what the
   PR comment and SARIF output point at.
4. **Register it** in the module's `*_RULES` tuple and add it to the module's
   `check_*` function.
5. **Add two golden cases** to `tests/test_rules.py`: the unsafe snippet (rule
   must fire) and its fixed twin (rule must not fire).
6. **Regenerate the docs**: `python tools/generate_rules_doc.py`. Update the
   README rules table and `CHANGELOG.md` by hand; `tests/test_docs.py` fails if
   any of them drift.

### Quality checklist

- Does it fire on `-- comment` or a `'string literal'`? It must not.
- Does it fire on a `$$ ... $$` body? It must not.
- Does it produce one finding per statement, not one per token?
- Is the message actionable without opening the file? Name the table/column.
- Is the penalty proportional? `error` ≥ 15 for data loss or production locks,
  `warning` 8–15, `info` ≤ 8.
- Did you add a `target_version` branch if PostgreSQL behaviour changed (see
  `PG006`, `PG011`)?

## Adding an output format

Add a `render_*` function in `src/postgres_doctor/report.py`, extend `FORMATS`
in `cli.py`, and add one assertion to `tests/test_cli.py`. Keep renderers pure:
report in, string out.

## Adding a migration runner

Append to `_RUNNER_MARKERS` in `src/postgres_doctor/runners.py`, then set the
correct default in `_PER_FILE_DEFAULT` or `_PER_STATEMENT_DEFAULT`. If the runner
requires reading a config value, extend `_mode_for` and add a test in
`tests/test_runners.py` for both the default and the override.

## Commit messages

Conventional commits, imperative mood, one logical change:

```
feat(rules): add PG016 for unpartitioned ATTACH PARTITION
fix(gitdiff): resolve paths before the containment check
docs: regenerate the rules reference
test: cover CRLF and BOM input
```

Explain the *why* in the body. If a change fixes a bug found by the PR gate, say
which finding exposed it.

## Reviewing a PR

- `gh pr checks` green, including the `postgres-doctor` job.
- New rule: positive fixture, negative twin, docs regenerated.
- No new runtime dependency, no network call, no `re.search` on raw text.
- Score changes: call them out in the PR body, because a penalty change silently
  rewrites everyone's baseline.
