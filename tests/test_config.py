"""The repository's own .pgdoctor.toml must stay honest.

Dogfooding means two things: the tool scans this repository, and the repository
configuration is a real, loadable file rather than aspirational documentation.
These tests keep the checked-in config in sync with the shipped defaults, so a
default change that is not reflected here fails the build.
"""

from __future__ import annotations

import tomllib
import unittest
from pathlib import Path

from postgres_doctor.config import DEFAULT_DIFF_BASE, DEFAULT_MIN_SCORE, DEFAULT_TARGET_VERSION, load_config

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / ".pgdoctor.toml"


class TestRepositoryConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.raw = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
        cls.section = cls.raw["tool"]["pgdoctor"]

    def test_config_exists_and_parses(self) -> None:
        self.assertTrue(CONFIG.is_file())
        self.assertIsInstance(self.section, dict)

    def test_loader_finds_the_repository_config(self) -> None:
        config = load_config(start=ROOT)
        self.assertEqual(Path(config.config_path).resolve(), CONFIG.resolve())

    def test_values_match_shipped_defaults(self) -> None:
        """If a default changes, this file must change with it."""
        self.assertEqual(self.section["min_score"], DEFAULT_MIN_SCORE)
        self.assertEqual(self.section["target_version"], DEFAULT_TARGET_VERSION)
        self.assertEqual(self.section["diff_base"], DEFAULT_DIFF_BASE)

    def test_no_rule_is_silenced_repository_wide(self) -> None:
        """Ignoring a rule here would hide a regression in the negative corpus."""
        self.assertEqual(self.section["ignore_rules"], [])
        self.assertEqual(self.section["only_rules"], [])

    def test_negative_corpora_stay_in_scope(self) -> None:
        config = load_config(start=ROOT)
        excludes = " ".join(config.ignore_paths + config.exclude)
        self.assertNotIn("fixtures", excludes)
        self.assertNotIn("demo", excludes)

    def test_repository_scan_does_not_crash_and_reports_the_negative_corpus(self) -> None:
        from postgres_doctor.scanner import scan_path

        report = scan_path(ROOT, config=load_config(start=ROOT))
        self.assertGreater(report.scanned_files, 0)
        self.assertGreater(len(report.findings), 0, "the unsafe fixtures should produce findings")
        self.assertLess(report.score, 100)
        self.assertFalse(report.passed)

    def test_positive_corpora_are_still_clean_under_the_repository_config(self) -> None:
        from postgres_doctor.scanner import scan_path

        config = load_config(start=ROOT)
        for target in (ROOT / "tests" / "fixtures" / "safe", ROOT / "demo" / "safe"):
            with self.subTest(target=str(target)):
                report = scan_path(target, config=config)
                self.assertEqual(report.findings, [])
                self.assertEqual(report.score, 100)

    def test_cli_uses_the_repository_config_by_default(self) -> None:
        import io
        from contextlib import redirect_stdout

        from postgres_doctor.cli import main

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(["scan", str(ROOT / "tests" / "fixtures" / "safe"), "--no-color"])
        self.assertEqual(code, 0)
        self.assertIn("100/100", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
