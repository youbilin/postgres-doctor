# Postgres Doctor Architecture

1. **Discovery Layer (`scanner.py`)**: Recursively finds `.sql` migrations (and planned Prisma/Alembic/Drizzle migrations + git PR diffs in P1).
2. **Rule Engine (`rules/`)**: Deterministic static checks grouped into `lock_safety` (`PG001`–`PG099`), `index_hygiene` (`PG101`–`PG199`), and `rls_security` (`PG201`–`PG299`).
3. **Health Scorer (`models.py`)**: Computes a deterministic `0–100` health score and pass/fail exit code against `--min-score`.
4. **Agent Skill Closed Loop (`skills/SKILL.md`)**: Guides AI coding agents to patch only flagged statements and re-verify until passing.
