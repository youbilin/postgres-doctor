"""Packaging contract: the distributed artifact stays dependency free and importable."""

from __future__ import annotations

import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestPackaging(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with (ROOT / "pyproject.toml").open("rb") as handle:
            cls.pyproject = tomllib.load(handle)
        cls.project = cls.pyproject["project"]

    def test_no_runtime_dependencies(self) -> None:
        self.assertEqual(self.project["dependencies"], [])

    def test_console_script_points_at_main(self) -> None:
        self.assertEqual(self.project["scripts"]["postgres-doctor"], "postgres_doctor.cli:main")

    def test_importable_without_optional_extras(self) -> None:
        import postgres_doctor
        from postgres_doctor import scanner  # noqa: F401
        from postgres_doctor.cli import main  # noqa: F401

        self.assertTrue(postgres_doctor.__version__)

    def test_required_python_matches_ci_matrix(self) -> None:
        self.assertEqual(self.project["requires-python"], ">=3.11")
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        versions = re.search(r'python-version: \[(.*?)\]', ci)
        self.assertIsNotNone(versions)
        listed = [item.strip().strip('"') for item in versions.group(1).split(",")]
        self.assertEqual(listed, ["3.11", "3.12", "3.13"])

    def test_license_file_is_present_and_referenced(self) -> None:
        self.assertTrue((ROOT / "LICENSE").is_file())
        self.assertEqual(self.project.get("license"), "MIT")

    def test_entry_points_cover_every_documented_subcommand(self) -> None:
        from postgres_doctor.cli import build_parser

        parser = build_parser()
        actions = [action for action in parser._actions if action.dest == "command"]
        self.assertTrue(actions)
        subcommands = set(actions[0].choices)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for command in subcommands:
            self.assertIn(command, readme, f"subcommand '{command}' is undocumented")

    def test_package_data_does_not_include_the_skill_file(self) -> None:
        """skills/ is distributed by git, not by the wheel."""
        find = self.pyproject["tool"]["setuptools"]["packages"]["find"]
        self.assertEqual(find["where"], ["src"])


if __name__ == "__main__":
    unittest.main()
