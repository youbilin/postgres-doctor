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

    def test_outside_a_repository_raises(self) -> None:
        with tempfile.TemporaryDirectory() as plain:
            with self.assertRaises(GitError):
                changed_files("main", cwd=Path(plain))


if __name__ == "__main__":
    unittest.main()
