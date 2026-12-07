"""Git diff integration for the PR incremental gate (``--diff``).

Only files that actually changed in the pull request are scored, because database
history migrations are immutable: a migration written last year cannot be fixed
today, and blocking new work on legacy debt destroys trust in the tool.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

DIFF_STATUSES = frozenset({"A", "M", "R", "C", "T"})


class GitError(RuntimeError):
    """Raised when the repository cannot be queried."""


@dataclass(frozen=True)
class ChangedFile:
    path: str
    status: str

    @property
    def is_added(self) -> bool:
        return self.status in {"A", "?"}


def _run_git(args: list[str], cwd: Path) -> str:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:  # pragma: no cover - env dependent
        raise GitError(f"cannot run git: {exc}") from exc
    if completed.returncode != 0:
        message = completed.stderr.strip() or completed.stdout.strip()
        raise GitError(message or f"git {' '.join(args)} failed")
    return completed.stdout


def repo_root(start: Path) -> Path:
    try:
        out = _run_git(["rev-parse", "--show-toplevel"], start)
    except GitError as exc:
        raise GitError("not inside a git repository") from exc
    return Path(out.strip())


def _ref_exists(ref: str, cwd: Path) -> bool:
    try:
        _run_git(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd)
        return True
    except GitError:
        return False


def _resolve_base(base: str, cwd: Path) -> str:
    """Resolve *base* to a commit-ish, tolerating a shallow or partial clone.

    Order: the literal ref, ``origin/<base>``, ``upstream/<base>``, then a
    ``git fetch`` of the base branch into a real remote-tracking ref. The last
    step matters in CI: ``actions/checkout`` with ``fetch-depth: 0`` plus a bare
    ``git fetch origin main`` only writes ``FETCH_HEAD``, leaving ``origin/main``
    undefined, which used to silently degrade the gate to ``HEAD~1`` and score
    zero files.
    """
    if "/" in base or base.startswith("refs/"):
        candidates = [base]
    else:
        candidates = [base, f"origin/{base}", f"upstream/{base}"]

    for candidate in candidates:
        if _ref_exists(candidate, cwd):
            return candidate

    branch = base.split("/")[-1]
    for remote in ("origin", "upstream"):
        try:
            _run_git(["fetch", "--no-tags", "--quiet", remote, branch], cwd)
        except GitError:
            continue
        # A plain fetch of a branch only updates FETCH_HEAD; materialise the remote ref too.
        try:
            _run_git(
                ["update-ref", f"refs/remotes/{remote}/{branch}", "FETCH_HEAD"],
                cwd,
            )
        except GitError:
            pass
        if _ref_exists(f"{remote}/{branch}", cwd):
            return f"{remote}/{branch}"
        if _ref_exists("FETCH_HEAD", cwd):
            return "FETCH_HEAD"

    raise GitError(
        f"cannot resolve diff base '{base}'. Pass a ref that exists locally, "
        f"for example --diff HEAD~1, or fetch it first."
    )


def _merge_base(base: str, cwd: Path) -> str:
    try:
        out = _run_git(["merge-base", base, "HEAD"], cwd)
        return out.strip()
    except GitError:
        return base


def changed_files(base: str = "origin/main", cwd: Path | None = None) -> list[ChangedFile]:
    """List SQL files added or modified between the merge base and the worktree."""
    cwd = cwd or Path.cwd()
    resolved = _resolve_base(base, cwd)
    start = _merge_base(resolved, cwd)

    diff_args = ["-c", "core.quotepath=false", "diff", "--name-status", "--diff-filter=ACMRT", start]
    output = _run_git(diff_args, cwd)
    files: dict[str, str] = {}
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status = parts[0][0]
        path = parts[-1]
        if path.endswith(".sql"):
            files[path] = status

    # Include untracked SQL files: a brand new migration is the most important thing to gate.
    try:
        untracked = _run_git(["ls-files", "--others", "--exclude-standard"], cwd)
    except GitError:  # pragma: no cover
        untracked = ""
    for line in untracked.splitlines():
        if line.endswith(".sql"):
            files.setdefault(line, "A")

    return [ChangedFile(path=path, status=status) for path, status in sorted(files.items())]


def changed_sql_under(target: Path, base: str, cwd: Path | None = None) -> list[Path]:
    """Changed SQL files resolved against *target* (a directory or file).

    Both sides of the containment check are resolved to absolute paths first.
    Comparing ``cwd / item.path`` (relative) against ``target.resolve()``
    (absolute) always raises ValueError, which silently dropped every changed
    file and made the PR gate pass on an empty set.
    """
    root = (cwd or Path.cwd()).resolve()
    scope = target.resolve()
    files = changed_files(base, root)
    resolved: list[Path] = []
    for item in files:
        candidate = (root / item.path).resolve()
        if not candidate.is_file():
            continue
        if scope.is_dir():
            try:
                candidate.relative_to(scope)
            except ValueError:
                continue
        elif candidate != scope:
            continue
        resolved.append(candidate)
    return resolved


def is_git_repo(path: Path) -> bool:
    try:
        _run_git(["rev-parse", "--is-inside-work-tree"], path)
        return True
    except GitError:
        return False
