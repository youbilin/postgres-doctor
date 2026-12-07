"""Migration runner detection: does this project wrap a file in one transaction?

``PG008`` (several ``CONCURRENTLY`` statements in one file) is only a real risk
when the runner executes the whole file inside a single transaction. This module
reads the runner's own configuration instead of guessing:

* **Alembic** — ``alembic.ini`` or ``env.py``: ``transaction_per_migration``.
* **Flyway** — ``flyway.conf``: ``flyway.postgresql.transactional.lock`` and the
  PostgreSQL default of one transaction per script.
* **Prisma** — ``schema.prisma`` / ``migrations/migration_lock.toml``: each
  migration file is applied in its own transaction.
* **Supabase** — ``config.toml``: migrations are wrapped per file.
* **Drizzle** — ``drizzle.config.*``: statements run individually unless the
  migration was generated as one batch.
* **Rails** — ``db/migrate``: each ``ActiveRecord::Migration`` runs in a
  transaction (``disable_ddl_transaction!`` opts out).
* **Goose / dbmate / raw psql** — ``-- +goose NO TRANSACTION`` / ``-- migrate:up``.

The detection returns an explicit ``TransactionMode`` so ``PG008`` can stay
silent when the project genuinely runs statements outside a transaction.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

TransactionMode = Literal["per-file", "per-statement", "unknown"]

_RUNNER_MARKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("alembic", ("alembic.ini", "alembic/env.py", "migrations/env.py")),
    ("flyway", ("flyway.conf", "conf/flyway.conf")),
    ("prisma", ("prisma/schema.prisma", "prisma/migrations/migration_lock.toml")),
    ("supabase", ("supabase/config.toml",)),
    ("drizzle", ("drizzle.config.ts", "drizzle.config.js", "drizzle.config.mjs", "drizzle.config.json")),
    ("rails", ("config/application.rb", "db/migrate")),
    ("goose", ("goose.yaml", "goose.yml")),
    ("dbmate", ("db/migrations",)),
    ("liquibase", ("liquibase.properties", "db/changelog")),
    ("sqitch", ("sqitch.conf", "sqitch.plan")),
)

# Runners whose default is one transaction per migration file.
_PER_FILE_DEFAULT = frozenset({"flyway", "prisma", "supabase", "rails", "liquibase"})

# Runners that execute statements individually by default.
_PER_STATEMENT_DEFAULT = frozenset({"goose", "dbmate", "sqitch"})

_NON_TRANSACTIONAL_HINTS = (
    "disable_ddl_transaction",
    "NO TRANSACTION",
    "transaction_per_migration = false",
    "transactional = false",
)

_TRANSACTIONAL_HINTS = (
    "transaction_per_migration = true",
    "transactional = true",
)


@dataclass(frozen=True)
class RunnerInfo:
    runner: str | None
    mode: TransactionMode
    evidence: str

    @property
    def wraps_file(self) -> bool:
        """True when the runner is known to wrap a whole migration file in one transaction."""
        return self.mode == "per-file"


def detect_runner(root: Path, max_levels: int = 4) -> RunnerInfo:
    """Inspect *root* (and its parents) for a migration runner's transaction behaviour.

    Migrations usually live in a subdirectory (``supabase/migrations``,
    ``prisma/migrations``, ``db/migrations``) while the runner config sits at the
    repository root, so the search walks upward a bounded number of levels and
    reports the closest match.
    """
    start = root if root.is_dir() else root.parent
    levels: list[Path] = []
    current = start
    for _ in range(max_levels + 1):
        levels.append(current)
        if current.parent == current:
            break
        current = current.parent

    for level in levels:
        for runner, markers in _RUNNER_MARKERS:
            for marker in markers:
                candidate = level / marker
                if not candidate.exists():
                    continue
                mode, evidence = _mode_for(runner, level)
                return RunnerInfo(runner=runner, mode=mode, evidence=f"{marker}: {evidence}")
    return RunnerInfo(runner=None, mode="unknown", evidence="no migration runner detected")


def _mode_for(runner: str, root: Path) -> tuple[TransactionMode, str]:
    project_text = _project_text(root)

    for hint in _TRANSACTIONAL_HINTS:
        if hint in project_text:
            return "per-file", f"{hint!r} forces one transaction per file"
    for hint in _NON_TRANSACTIONAL_HINTS:
        if hint in project_text:
            return "per-statement", f"{hint!r} opts out of the implicit transaction"

    if runner in _PER_FILE_DEFAULT:
        return "per-file", f"{runner} runs each migration file in its own transaction by default"
    if runner in _PER_STATEMENT_DEFAULT:
        return "per-statement", f"{runner} runs statements individually by default"
    if runner == "alembic":
        return "per-file", _alembic_mode(root)
    return "unknown", f"{runner} transaction boundary is not configured explicitly"


def _alembic_mode(root: Path) -> str:
    for candidate in (root / "migrations" / "env.py", root / "alembic" / "env.py"):
        if not candidate.is_file():
            continue
        text = candidate.read_text(encoding="utf-8", errors="replace")
        if re.search(r"transaction_per_migration\s*=\s*True", text):
            return "env.py sets transaction_per_migration=True: one transaction per revision"
        if re.search(r"transaction_per_migration\s*=\s*False", text):
            return "env.py sets transaction_per_migration=False: statements run outside one transaction"
    return "Alembic defaults to one transaction per upgrade() call: a CONCURRENTLY statement fails there"


def _project_text(root: Path, limit: int = 32_000) -> str:
    """Cheap concatenation of the small config files that matter."""
    candidates = [
        "alembic.ini",
        "flyway.conf",
        "conf/flyway.conf",
        "supabase/config.toml",
        "prisma/schema.prisma",
        "db/migrate/001_init.rb",
    ]
    chunks: list[str] = []
    for name in candidates:
        path = root / name
        if path.is_file():
            try:
                chunks.append(path.read_text(encoding="utf-8", errors="replace")[: limit // 4])
            except OSError:
                continue
    # Rails' disable_ddl_transaction! lives in the migration itself; scan a few.
    migrate_dir = root / "db" / "migrate"
    if migrate_dir.is_dir():
        for migration in sorted(migrate_dir.glob("*.rb"))[:20]:
            try:
                chunks.append(migration.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
    return "\n".join(chunks)
