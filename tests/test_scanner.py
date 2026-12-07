import unittest
from pathlib import Path

from postgres_doctor.scanner import scan_path, scan_sql_text


class TestPostgresDoctorScanner(unittest.TestCase):
    def test_unsafe_migration_flags_lock_index_and_rls(self) -> None:
        fixture = Path(__file__).parent / "fixtures" / "unsafe_migration.sql"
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


if __name__ == "__main__":
    unittest.main()
