"""Fixture-driven end-to-end tests: the unsafe corpus must fail, the fixed corpus must pass."""

from __future__ import annotations

import unittest
from pathlib import Path

from postgres_doctor.scanner import scan_path

FIXTURES = Path(__file__).parent / "fixtures"


class TestFixtures(unittest.TestCase):
    def test_unsafe_corpus_fails_the_gate(self) -> None:
        report = scan_path(FIXTURES / "unsafe", min_score=90)
        self.assertFalse(report.passed)
        self.assertLess(report.score, 50)
        fired = {item.rule_id for item in report.findings}
        for expected in ("PG001", "PG002", "PG003", "PG004", "PG005", "PG007", "PG009", "PG010",
                         "PG101", "PG102", "PG104", "PG106", "PG201", "PG205"):
            self.assertIn(expected, fired, f"{expected} missing from the unsafe corpus")

    def test_safe_corpus_scores_100(self) -> None:
        report = scan_path(FIXTURES / "safe", min_score=100)
        self.assertEqual(report.findings, [])
        self.assertEqual(report.score, 100)
        self.assertTrue(report.passed)
        self.assertEqual(report.scanned_files, 2)

    def test_scanning_a_single_file_works(self) -> None:
        report = scan_path(FIXTURES / "safe" / "001_orders.sql", min_score=100)
        self.assertEqual(report.score, 100)
        self.assertEqual(report.scanned_files, 1)


if __name__ == "__main__":
    unittest.main()
