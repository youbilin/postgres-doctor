"""Scanner-level tests: the two public entry points and their contracts."""

from __future__ import annotations

import unittest
from pathlib import Path

from postgres_doctor.config import Config
from postgres_doctor.scanner import analyze_text, scan_path, scan_sql_text


class TestPostgresDoctorScanner(unittest.TestCase):
    def test_unsafe_migration_flags_lock_index_and_rls(self) -> None:
        fixture = Path(__file__).parent / "fixtures" / "unsafe" / "001_orders.sql"
        report = scan_path(fixture, min_score=80)

        rule_ids = {finding.rule_id for finding in report.findings}
        self.assertIn("PG001", rule_ids)
        self.assertIn("PG002", rule_ids)
        self.assertIn("PG101", rule_ids)
        self.assertIn("PG201", rule_ids)
        self.assertLess(report.score, 100)
        self.assertFalse(report.passed)

    def test_safe_concurrent_index_scores_100(self) -> None:
        safe_sql = "CREATE INDEX CONCURRENTLY idx_orders_created_at ON orders (created_at);\n"
        report = scan_sql_text("safe.sql", safe_sql, min_score=80)

        self.assertEqual(report.score, 100)
        self.assertEqual(len(report.findings), 0)
        self.assertTrue(report.passed)

    def test_findings_carry_location_and_fix(self) -> None:
        report = scan_sql_text("m.sql", "\n\nSELECT * FROM orders;\n", min_score=80)
        finding = report.findings[0]
        self.assertEqual(finding.rule_id, "PG101")
        self.assertEqual(finding.line, 3)
        self.assertEqual(finding.column, 8)
        self.assertTrue(finding.suggestion)
        self.assertEqual(finding.snippet, "SELECT * FROM orders;")

    def test_analyze_text_respects_rule_filters(self) -> None:
        config = Config(ignore_rules=["PG101"])
        findings = analyze_text("m.sql", "SELECT * FROM orders;", config=config)
        self.assertEqual(findings, [])

    def test_missing_directory_yields_empty_report(self) -> None:
        report = scan_path(Path("definitely/not/here"), min_score=80)
        self.assertEqual(report.scanned_files, 0)
        self.assertEqual(report.score, 100)
        self.assertTrue(report.passed)

    def test_report_serialises_to_json_safe_dict(self) -> None:
        report = scan_path(Path(__file__).parent / "fixtures" / "unsafe", min_score=80)
        payload = report.to_dict()
        self.assertIsInstance(payload["findings"], list)
        self.assertIn("grade", payload)
        self.assertIn("files", payload)


if __name__ == "__main__":
    unittest.main()
