"""SQL file discovery: explicit paths, directory walks and ORM migration layouts.

Recognised ORM / framework layouts (used for the default discovery order and for
``--changed-only`` labelling, never for content magics):

* raw SQL directories (``migrations/``, ``db/migrate``, ``sql/``)
* Alembic / SQLAlchemy (``alembic/versions/*.py`` rendered SQL, ``migrations/versions``)
* Prisma (``prisma/migrations/<ts>/migration.sql``)
* Drizzle (``drizzle/*.sql``, ``drizzle/meta``)
* Supabase (``supabase/migrations/*.sql``)
* Flyway (``sql/V*__*.sql``, ``db/migration/V*__*.sql``)
* Liquibase / Rails / Django (``*.sql`` under the migration directory)
"""

from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        "dist",
        "build",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".idea",
        ".vscode",
        "target",
        "vendor",
        ".next",
        ".turbo",
    }
)

ORM_SIGNATURES: dict[str, tuple[str, ...]] = {
    "prisma": ("prisma/migrations",),
    "drizzle": ("drizzle",),
    "supabase": ("supabase/migrations",),
    "alembic": ("alembic/versions", "migrations/versions"),
    "flyway": ("sql", "db/migration", "migrations"),
    "rails": ("db/migrate",),
    "liquibase": ("db/changelog",),
    "raw-sql": ("migrations", "sql", "db", "schema"),
}

SQL_MAX_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class DiscoveredFile:
    path: Path
    display: str
    orm: str | None = None


def detect_orms(root: Path) -> list[str]:
    """Return detection labels for ORM/framework migration layouts under *root*."""
    found: list[str] = []
    for name, prefixes in ORM_SIGNATURES.items():
        for prefix in prefixes:
            candidate = root / prefix
            if candidate.exists() and candidate.is_dir():
                found.append(name)
                break
        else:
            marker = root / "prisma" / "schema.prisma"
            if name == "prisma" and marker.is_file():
                found.append(name)
    return found


def _matches_any(relative: str, patterns: list[str]) -> bool:
    if not patterns:
        return False
    for pattern in patterns:
        if fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch("/" + relative, pattern):
            return True
        if pattern.endswith("/") and relative.startswith(pattern.rstrip("/") + "/"):
            return True
    return False


def discover_sql_files(
    target: str | Path,
    *,
    include: list[str] | None = None,
    exclude: list[str] | None = None,
    ignore_paths: list[str] | None = None,
    root: Path | None = None,
) -> tuple[list[DiscoveredFile], list[str]]:
    """Collect SQL files under *target*.

    Returns ``(files, skipped)`` where *skipped* names files that were filtered or
    too large. Symlinks are never followed, so a scan cannot escape the tree.
    """
    path = Path(target)
    include = include or ["**/*.sql"]
    exclude = exclude or []
    ignore_paths = ignore_paths or []
    skipped: list[str] = []

    if path.is_file():
        if _matches_any(path.name, ignore_paths):
            return [], [str(path)]
        return [DiscoveredFile(path=path, display=str(path), orm=_guess_orm(path))], skipped
    if not path.exists():
        return [], [str(path)]

    base = root or path
    root_orms = detect_orms(base)
    files: list[DiscoveredFile] = []

    for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
        dirnames[:] = sorted(name for name in dirnames if name not in DEFAULT_EXCLUDED_DIRS)
        try:
            relative_dir = Path(dirpath).resolve().relative_to(base.resolve()).as_posix()
        except ValueError:
            relative_dir = Path(dirpath).as_posix()
        if relative_dir == ".":
            relative_dir = ""

        for filename in sorted(filenames):
            if not filename.endswith(".sql"):
                continue
            full = Path(dirpath) / filename
            relative = f"{relative_dir}/{filename}" if relative_dir else filename
            if _matches_any(relative, exclude) or _matches_any(relative, ignore_paths):
                skipped.append(relative)
                continue
            if not _matches_any(relative, include):
                skipped.append(relative)
                continue
            if _too_large(full):
                skipped.append(relative)
                continue
            files.append(
                DiscoveredFile(
                    path=full,
                    display=relative,
                    orm=_orm_for_path(relative, root_orms),
                )
            )

    files.sort(key=lambda item: item.display)
    return files, skipped


def _too_large(path: Path) -> bool:
    try:
        return path.stat().st_size > SQL_MAX_BYTES
    except OSError:
        return True


def _guess_orm(path: Path) -> str | None:
    parts = path.as_posix()
    for name, prefixes in ORM_SIGNATURES.items():
        for prefix in prefixes:
            if f"/{prefix}/" in parts or f"/{prefix}" == parts[-len(prefix) - 1 :]:
                return name
    return None


def _orm_for_path(relative: str, available: list[str]) -> str | None:
    for name in available:
        for prefix in ORM_SIGNATURES[name]:
            if relative.startswith(prefix + "/"):
                return name
    return None
