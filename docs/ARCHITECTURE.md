# Postgres Doctor Architecture

Postgres Doctor is a **deterministic, offline static analyser**. It never opens a
database connection, never runs the SQL it reads, and produces the same report
for the same input on every machine.

## 1. Pipeline

```text
[SQL files / migration dirs / git PR diff]
                 │
                 ▼
  ┌─────────────────────────────────────────────┐
  │ 1. Discovery (discovery.py, gitdiff.py)     │
  │    · recursive *.sql walk, dependency dirs  │
  │      pruned, 4 MB ceiling, no symlinks      │
  │    · ORM layout detection (Prisma, Drizzle, │
  │      Supabase, Alembic, Flyway, Rails)      │
  │    · --diff: merge-base → changed files     │
  └───────────────────┬─────────────────────────┘
                      │ file text
                      ▼
  ┌─────────────────────────────────────────────┐
  │ 2. Lexical layer (sql/lexer.py)             │
  │    comments, strings, dollar quotes,        │
  │    quoted identifiers → Token(kind,text,    │
  │    line,column,start,end)                   │
  └───────────────────┬─────────────────────────┘
                      │ tokens
                      ▼
  ┌─────────────────────────────────────────────┐
  │ 3. Statement layer (sql/statements.py)      │
  │    depth-aware ';' splitting, transaction   │
  │    block tracking, starts_with/contains     │
  └───────────────────┬─────────────────────────┘
                      │ Statement[]
                      ▼
  ┌─────────────────────────────────────────────┐
  │ 4. Rule engine (rules/)                     │
  │    lock_safety  PG001–PG012                 │
  │    query hygiene PG101–PG110                │
  │    rls_security PG201–PG208                 │
  └───────────────────┬─────────────────────────┘
                      │ Finding[] (rule, severity, file, line, col, fix, penalty)
                      ▼
  ┌─────────────────────────────────────────────┐
  │ 5. Scoring (scoring.py)                     │
  │    per-rule penalty, diminishing returns,   │
  │    per-rule caps → 0–100 + grade            │
  └───────────────────┬─────────────────────────┘
                      │ DiagnosisReport
                      ▼
  ┌─────────────────────────────────────────────┐
  │ 6. Rendering (report.py)                    │
  │    text / json / markdown / sarif / github  │
  └───────────────────┬─────────────────────────┘
                      │
                      ▼
        CLI exit code 0 (pass) / 1 (below threshold)
                      │
                      ▼ (with the Agent Skill)
   Coding agent patches only the flagged lines → re-runs → green
```

## 2. Why a hand-written lexer instead of `pglast`

`pglast`/`libpg_query` gives a real parse tree but ships a native wheel, which
breaks `uvx postgres-doctor` on exotic platforms and adds ~10 MB to CI. The
failure modes that actually cause false positives in SQL linters are **lexical**,
not grammatical:

| False positive source | Regex linter | This lexer |
| --- | --- | --- |
| `-- CREATE INDEX ...` | fires | ignored |
| `/* /* nested */ */` | leaks | ignored |
| `'CREATE INDEX ...'` literal | fires | ignored |
| `$$ ... $$` function body | fires | one opaque token |
| `"Quoted ""Ident"""` | mangled | normalised |

The grammar that remains after tokenisation (`CREATE [UNIQUE] INDEX ... ON`,
`ALTER TABLE <name> <action>, <action>`) is shallow enough to walk with token
indices and paren depth, and that walk is fully testable — see
`tests/test_rules.py`'s golden corpus.

## 3. Scoring model

```text
score = clamp(0, 100, 100 − Σ_rules min(cap_rule, Σ_hits penalty_hit × weight_hit))

weight_hit = 1.0, 1.0, 0.5, 0.25, 0.1  (the 5th and later hits of one rule in one file)
```

* Grouping key is `(file, rule_id)`, so a repo-wide `SELECT *` habit scattered
  over fifty files is charged per file, but one noisy file cannot zero the score.
* Penalties are declared next to the rule metadata (`RuleMeta.penalty`), so the
  docs, `postgres-doctor rules`, and the report always agree.
* Ordering is deterministic: findings sort by `(file, line, column, rule_id)`.

## 4. Diff gating

`--diff BASE` resolves `BASE` → merge-base with `HEAD` → `git diff --name-status
--diff-filter=ACMRT`, then unions untracked `.sql` files. Only those paths are
scored. Rationale: applied migrations are immutable history — a 2021 migration
written without `CONCURRENTLY` cannot be fixed in 2026, so gating on it would
only teach developers to disable the tool.

## 5. Module boundaries

| Module | Responsibility | Must not |
| --- | --- | --- |
| `discovery.py` | find files, classify ORM layout | parse SQL |
| `sql/` | text → tokens → statements | know about rules |
| `rules/` | statements → findings | touch the filesystem |
| `scoring.py` | findings → score | know about file formats |
| `report.py` | report → bytes | recompute findings |
| `cli.py` | argv → orchestration → exit code | implement analysis |
| `gitdiff.py` | git plumbing | parse SQL |

Every layer is importable on its own; `scanner.analyze_text()` is the only
function the rules layer needs, which is what lets the tests drive rules with
inline SQL strings.

## 6. Extension points

* **New rule**: add a `RuleMeta` + a generator function in the matching
  `rules/*.py`, register the meta tuple, add one golden-corpus row.
* **New ORM layout**: append to `ORM_SIGNATURES` in `discovery.py`.
* **New output format**: add a renderer in `report.py` and a `FORMATS` entry.
* **Deeper semantics**: install the `[ast]` extra and let a rule opt into a
  `sqlglot` expression tree; the token layer stays the default.
