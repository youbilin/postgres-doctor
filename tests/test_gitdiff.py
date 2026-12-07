"""Tests for the git diff PR gate."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from postgres_doctor.gitdiff import GitError, changed_files, is_git_repo


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(
        ["git", "-c", "user.email=test@example.com", "-c", "user.name=Test", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
    )


class TestGitDiff(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        _git("init", "-b", "main", cwd=self.repo)
        (self.repo / "migrations").mkdir()
        (self.repo / "migrations" / "001_init.sql").write_text("SELECT 1;\n", encoding="utf-8")
        (self.repo / "README.md").write_text("hi\n", encoding="utf-8")
        _git("add", "-A", cwd=self.repo)
        _git("commit", "-m", "init", cwd=self.repo)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_changed_files_include_new_migration(self) -> None:
        (self.repo / "migrations" / "002_additive.sql").write_text(
            "CREATE INDEX i ON t (a);\n", encoding="utf-8"
        )
        files = changed_files("main", cwd=self.repo)
        paths = [item.path for item in files]
        self.assertIn("migrations/002_additive.sql", paths)
        self.assertNotIn("README.md", paths)

    def test_unmodified_sql_is_not_reported(self) -> None:
        files = changed_files("main", cwd=self.repo)
        self.assertEqual(files, [])

    def test_is_git_repo(self) -> None:
        self.assertTrue(is_git_repo(self.repo))
        with tempfile.TemporaryDirectory() as plain:
            self.assertFalse(is_git_repo(Path(plain)))

    def test_explicit_ref_is_not_prefixed(self) -> None:
        """A ref that already carries a remote prefix must not be doubled to origin/origin/main."""
        (self.repo / "migrations" / "003.sql").write_text("SELECT 1;\n", encoding="utf-8")
        _git("add", "-A", cwd=self.repo)
        _git("commit", "-m", "003", cwd=self.repo)
        files = changed_files("HEAD~1", cwd=self.repo)
        self.assertIn("migrations/003.sql", [item.path for item in files])

    def test_fetch_only_base_still_finds_the_change(self) -> None:
        """CI: `git fetch origin main` writes FETCH_HEAD but no origin/main ref.

        Without the fallback this used to degrade to HEAD~1 and silently score zero
        files, so the gate passed while an unsafe migration sat in the PR.
        """
        remote = Path(self.tmp.name + "-remote")
        remote.mkdir()
        subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], check=True, capture_output=True)
        _git("remote", "add", "origin", str(remote), cwd=self.repo)
        _git("push", "--quiet", "origin", "main", cwd=self.repo)  # remote main == commit A

        (self.repo / "migrations" / "004.sql").write_text("SELECT 1;\n", encoding="utf-8")
        _git("add", "-A", cwd=self.repo)
        _git("commit", "-m", "004", cwd=self.repo)  # local is now ahead of origin/main

        # Reproduce the CI shape: no local main, no remote-tracking ref, only FETCH_HEAD.
        _git("update-ref", "-d", "refs/remotes/origin/main", cwd=self.repo)
        _git("update-ref", "-d", "refs/heads/main", cwd=self.repo)
        _git("fetch", "--no-tags", "origin", "main", cwd=self.repo)

        files = changed_files("main", cwd=self.repo)
        self.assertIn("migrations/004.sql", [item.path for item in files])

    def test_outside_a_repository_raises(self) -> None:
        with tempfile.TemporaryDirectory() as plain:
            with self.assertRaises(GitError):
                changed_files("main", cwd=Path(plain))


if __name__ == "__main__":
    unittest.main()
