"""Robustness: the analyser must never crash on adversarial or malformed input."""

from __future__ import annotations

import random
import time
import unittest

from postgres_doctor.config import Config
from postgres_doctor.scanner import scan_sql_text
from postgres_doctor.sql.lexer import tokenize
from postgres_doctor.sql.statements import split_statements

ALPHABET = [
    "SELECT", "*", "FROM", "t", ";", "(", ")", "CREATE", "INDEX", "CONCURRENTLY", "ON",
    "ALTER", "TABLE", "ADD", "COLUMN", "NOT", "NULL", "'", "--", "/*", "*/", "$$", '"',
    "::", "||", "BEGIN", "COMMIT", "UPDATE", "SET", "DELETE", "WHERE", "1", "2.5", "$1",
    ",", ".", "->>", "/", "*", "DROP", "TRUNCATE", "GRANT", "PUBLIC", "PRIMARY", "KEY",
]


class TestRobustness(unittest.TestCase):
    def test_random_token_soup_never_crashes(self) -> None:
        rng = random.Random(20261207)
        started = time.perf_counter()
        for _ in range(300):
            sql = " ".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 60)))
            report = scan_sql_text("fuzz.sql", sql, min_score=0)
            self.assertGreaterEqual(report.score, 0)
            self.assertLessEqual(report.score, 100)
        self.assertLess(time.perf_counter() - started, 30)

    def test_truncated_tokens_are_tolerated(self) -> None:
        for fragment in ("'unterminated", "/* never closed", '"open ident', "$$body", "E'", "$tag$x"):
            with self.subTest(fragment=fragment):
                self.assertIsInstance(tokenize(fragment), list)

    def test_empty_and_whitespace_input(self) -> None:
        for sql in ("", " ", "\n\n\n", "\t\r\n"):
            report = scan_sql_text("empty.sql", sql, min_score=80)
            self.assertEqual(report.score, 100)
            self.assertTrue(report.passed)

    def test_deeply_nested_parens(self) -> None:
        depth = 5000
        sql = "SELECT " + "(" * depth + "1" + ")" * depth + ";"
        report = scan_sql_text("deep.sql", sql, min_score=0)
        self.assertIsInstance(report.score, int)

    def test_very_long_line(self) -> None:
        sql = "SELECT " + ", ".join(f"c{n}" for n in range(20_000)) + " FROM big;"
        report = scan_sql_text("wide.sql", sql, min_score=0)
        self.assertIsInstance(report.score, int)

    def test_binary_ish_content(self) -> None:
        sql = "\x00\x01\x02 CREATE TABLE t (\x03id\x04 uuid);"
        report = scan_sql_text("bin.sql", sql, min_score=0)
        self.assertIsInstance(report.score, int)

    def test_unbalanced_parens_do_not_hang(self) -> None:
        sql = "CREATE TABLE t ((((" + "SELECT * FROM x;" * 50
        statements = split_statements(sql)
        self.assertGreaterEqual(len(statements), 1)

    def test_pathological_repetition_is_fast(self) -> None:
        sql = "SELECT * FROM orders;\n" * 2000
        started = time.perf_counter()
        report = scan_sql_text("many.sql", sql, min_score=0)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 10)
        self.assertGreaterEqual(len(report.findings), 1)

    def test_unicode_identifiers_and_literals(self) -> None:
        sql = (
            "CREATE TABLE 用户 (id uuid PRIMARY KEY, 名称 text);\n"
            "INSERT INTO 用户 (id, 名称) VALUES ('00000000-0000-0000-0000-000000000000', '张三');\n"
        )
        report = scan_sql_text("unicode.sql", sql, min_score=80)
        self.assertNotIn("PG014", {item.rule_id for item in report.findings})

    def test_crlf_and_bom_files(self) -> None:
        sql = "\ufeffCREATE INDEX i ON t (a);\r\nSELECT * FROM t;\r\n"
        report = scan_sql_text("crlf.sql", sql, min_score=0)
        self.assertIn("PG001", {item.rule_id for item in report.findings})

    def test_version_override_never_breaks(self) -> None:
        for version in (11, 12, 13, 14, 15, 16, 17, 18):
            report = scan_sql_text(
                "v.sql",
                "ALTER TYPE s ADD VALUE 'x';",
                min_score=0,
                config=Config(target_version=version),
            )
            self.assertIn("PG011", {item.rule_id for item in report.findings})


if __name__ == "__main__":
    unittest.main()
