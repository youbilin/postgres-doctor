"""Tests for the finding tracer and the version-aware rule behaviour."""

from __future__ import annotations

import unittest
from pathlib import Path

from postgres_doctor.config import Config
from postgres_doctor.scanner import scan_sql_text
from postgres_doctor.trace import parse_location, render_trace, trace_finding


class TestParseLocation(unittest.TestCase):
    def test_plain_path_line(self) -> None:
        path, line, rule = parse_location("migrations/001.sql:12")
        self.assertEqual(path, Path("migrations/001.sql"))
        self.assertEqual(line, 12)
        self.assertIsNone(rule)

    def test_with_rule(self) -> None:
        path, line, rule = parse_location("a.sql:3:PG001")
        self.assertEqual((path, line, rule), (Path("a.sql"), 3, "PG001"))

    def test_windows_drive_letter(self) -> None:
        path, line, rule = parse_location(r"D:\repo\m.sql:7:pg101")
        self.assertEqual(line, 7)
        self.assertEqual(rule, "PG101")
        self.assertTrue(str(path).endswith("m.sql"))

    def test_bad_input(self) -> None:
        with self.assertRaises(ValueError):
            parse_location("no-line.sql")
        with self.assertRaises(ValueError):
            parse_location("a.sql:notanumber")


class TestTrace(unittest.TestCase):
    def test_trace_reports_the_offending_statement_and_tokens(self) -> None:
        sql = "CREATE TABLE t (id int);\n\nCREATE INDEX i ON t (id);\n"
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.sql"
            path.write_text(sql, encoding="utf-8")
            trace = trace_finding(path, 3, None, Config())
            self.assertEqual(len(trace.statements), 1)
            self.assertEqual(trace.findings[0].rule_id, "PG001")
            rendered = render_trace(trace)
            self.assertIn("PG001", rendered)
            self.assertIn("CREATE", rendered)
            self.assertIn("Statement #1", rendered)

    def test_trace_on_a_comment_line_reports_nothing(self) -> None:
        import tempfile

        sql = "-- CREATE INDEX i ON t (id);\nSELECT 1;\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.sql"
            path.write_text(sql, encoding="utf-8")
            trace = trace_finding(path, 1, None, Config())
            self.assertEqual(trace.findings, [])
            self.assertIn("No finding matched", render_trace(trace))

    def test_trace_with_rule_filter(self) -> None:
        import tempfile

        sql = "ALTER TABLE t ADD COLUMN x uuid NOT NULL;\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.sql"
            path.write_text(sql, encoding="utf-8")
            only_pg002 = trace_finding(path, 1, "PG002", Config())
            self.assertEqual({item.rule_id for item in only_pg002.findings}, {"PG002"})


class TestVersionAwareRules(unittest.TestCase):
    def test_constant_default_is_fine_on_pg11_plus(self) -> None:
        sql = "ALTER TABLE orders ADD COLUMN x uuid DEFAULT '00000000-0000-0000-0000-000000000000' NOT NULL;\n"
        modern = scan_sql_text("t.sql", sql, min_score=0, config=Config(target_version=16))
        legacy = scan_sql_text("t.sql", sql, min_score=0, config=Config(target_version=10))
        self.assertNotIn("PG006", {item.rule_id for item in modern.findings})
        self.assertIn("PG006", {item.rule_id for item in legacy.findings})

    def test_enum_add_value_severity_depends_on_version(self) -> None:
        sql = "ALTER TYPE status ADD VALUE 'x';\n"
        modern = scan_sql_text("t.sql", sql, min_score=0, config=Config(target_version=16))
        legacy = scan_sql_text("t.sql", sql, min_score=0, config=Config(target_version=11))
        modern_finding = next(item for item in modern.findings if item.rule_id == "PG011")
        legacy_finding = next(item for item in legacy.findings if item.rule_id == "PG011")
        self.assertEqual(modern_finding.severity, "warning")
        self.assertEqual(legacy_finding.severity, "error")
        self.assertLess(modern_finding.penalty, legacy_finding.penalty)


if __name__ == "__main__":
    unittest.main()
