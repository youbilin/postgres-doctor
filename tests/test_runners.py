"""Migration runner detection and its effect on PG008."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from postgres_doctor.config import Config
from postgres_doctor.runners import detect_runner
from postgres_doctor.scanner import scan_path, scan_sql_text

TWO_INDEXES = (
    "CREATE INDEX CONCURRENTLY idx_a ON t (a);\n"
    "CREATE INDEX CONCURRENTLY idx_b ON t (b);\n"
)


def _pg008(config: Config) -> bool:
    report = scan_sql_text("m.sql", TWO_INDEXES, min_score=0, config=config)
    return any(item.rule_id == "PG008" for item in report.findings)


class TestRunnerDetection(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write(self, relative: str, content: str = "") -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_no_runner(self) -> None:
        info = detect_runner(self.root)
        self.assertIsNone(info.runner)
        self.assertEqual(info.mode, "unknown")

    def test_flyway_is_per_file(self) -> None:
        self._write("flyway.conf", "flyway.url=jdbc:postgresql://localhost/db\n")
        info = detect_runner(self.root)
        self.assertEqual((info.runner, info.mode), ("flyway", "per-file"))
        self.assertTrue(info.wraps_file)

    def test_prisma_is_per_file(self) -> None:
        self._write("prisma/schema.prisma", "datasource db {\n  provider = \"postgresql\"\n}\n")
        info = detect_runner(self.root)
        self.assertEqual((info.runner, info.mode), ("prisma", "per-file"))

    def test_goose_is_per_statement(self) -> None:
        self._write("goose.yaml", "database: postgres://localhost/db\n")
        info = detect_runner(self.root)
        self.assertEqual((info.runner, info.mode), ("goose", "per-statement"))
        self.assertFalse(info.wraps_file)

    def test_rails_disable_ddl_transaction_opts_out(self) -> None:
        self._write("db/migrate/20240101_add_index.rb", "class AddIndex < ActiveRecord::Migration[7.1]\n  disable_ddl_transaction!\nend\n")
        info = detect_runner(self.root)
        self.assertEqual((info.runner, info.mode), ("rails", "per-statement"))

    def test_alembic_env_transaction_per_migration(self) -> None:
        self._write("alembic.ini", "[alembic]\nscript_location = alembic\n")
        self._write("alembic/env.py", "context.configure(connection=connection, target_metadata=target_metadata, transaction_per_migration=True)\n")
        info = detect_runner(self.root)
        self.assertEqual((info.runner, info.mode), ("alembic", "per-file"))

    def test_alembic_default_explains_the_risk(self) -> None:
        self._write("alembic.ini", "[alembic]\nscript_location = alembic\n")
        info = detect_runner(self.root)
        self.assertEqual(info.mode, "per-file")
        self.assertIn("CONCURRENTLY", info.evidence)


class TestPG008RunnerAwareness(unittest.TestCase):
    def test_warns_when_runner_unknown(self) -> None:
        self.assertTrue(_pg008(Config(transaction_mode="unknown")))

    def test_warns_when_runner_is_per_file(self) -> None:
        config = Config(transaction_mode="per-file", runner="flyway")
        report = scan_sql_text("m.sql", TWO_INDEXES, min_score=0, config=config)
        finding = next(item for item in report.findings if item.rule_id == "PG008")
        self.assertIn("flyway", finding.message)

    def test_silent_when_runner_runs_statements_individually(self) -> None:
        self.assertFalse(_pg008(Config(transaction_mode="per-statement")))

    def test_scan_path_detects_runner_from_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "goose.yaml").write_text("database: postgres://x/y\n", encoding="utf-8")
            migrations = root / "db" / "migrations"
            migrations.mkdir(parents=True)
            (migrations / "001.sql").write_text(TWO_INDEXES, encoding="utf-8")

            report = scan_path(migrations, min_score=0)
            self.assertNotIn("PG008", {item.rule_id for item in report.findings})

    def test_scan_path_detects_flyway(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "flyway.conf").write_text("flyway.url=jdbc:postgresql://x/y\n", encoding="utf-8")
            migrations = root / "migrations"
            migrations.mkdir()
            (migrations / "V1__indexes.sql").write_text(TWO_INDEXES, encoding="utf-8")

            report = scan_path(migrations, min_score=0)
            self.assertIn("PG008", {item.rule_id for item in report.findings})


if __name__ == "__main__":
    unittest.main()
