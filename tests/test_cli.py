"""CLI, configuration and discovery tests (end-to-end through ``main``)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from postgres_doctor.cli import main
from postgres_doctor.config import Config, ConfigError, find_config_file, load_config
from postgres_doctor.discovery import detect_orms, discover_sql_files


def run_cli(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class TestCli(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write(self, relative: str, content: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_help_and_version(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            run_cli("--version")
        self.assertEqual(raised.exception.code, 0)
        code, out, _ = run_cli()
        self.assertEqual(code, 0)
        self.assertIn("scan", out)
        code, out, _ = run_cli("version")
        self.assertEqual(code, 0)
        self.assertIn("0.2.", out)

    def test_scan_failing_migration_exits_1(self) -> None:
        self._write("migrations/001_bad.sql", "CREATE INDEX idx ON orders (user_id);\n")
        code, out, _ = run_cli("scan", str(self.root / "migrations"), "--min-score", "90", "--no-color")
        self.assertEqual(code, 1)
        self.assertIn("PG001", out)
        self.assertIn("FAIL", out)

    def test_scan_clean_migration_exits_0(self) -> None:
        self._write("migrations/001_ok.sql", "CREATE INDEX CONCURRENTLY idx ON orders (user_id);\n")
        code, _, _ = run_cli("scan", str(self.root / "migrations"), "--no-color")
        self.assertEqual(code, 0)

    def test_json_format_is_machine_readable(self) -> None:
        self._write("m.sql", "SELECT * FROM orders;\n")
        code, out, _ = run_cli("scan", str(self.root / "m.sql"), "--format", "json", "--min-score", "0")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["scanned_files"], 1)
        self.assertIn("score", payload)
        self.assertEqual(payload["findings"][0]["rule_id"], "PG101")
        self.assertIn("column", payload["findings"][0])

    def test_markdown_format_has_table(self) -> None:
        self._write("m.sql", "SELECT * FROM orders;\n")
        _, out, _ = run_cli("scan", str(self.root / "m.sql"), "--format", "markdown", "--min-score", "0")
        self.assertIn("| Rule | Severity |", out)
        self.assertIn("PG101", out)

    def test_sarif_format(self) -> None:
        self._write("m.sql", "SELECT * FROM orders;\n")
        _, out, _ = run_cli("scan", str(self.root / "m.sql"), "--format", "sarif", "--min-score", "0")
        payload = json.loads(out)
        self.assertEqual(payload["version"], "2.1.0")
        self.assertEqual(payload["runs"][0]["results"][0]["ruleId"], "PG101")

    def test_github_format_emits_workflow_commands(self) -> None:
        self._write("m.sql", "CREATE INDEX i ON t (a);\n")
        _, out, _ = run_cli("scan", str(self.root / "m.sql"), "--format", "github", "--min-score", "0")
        self.assertIn("::error file=", out)

    def test_ignore_rule(self) -> None:
        self._write("m.sql", "SELECT * FROM orders;\n")
        code, _, _ = run_cli("scan", str(self.root / "m.sql"), "--ignore", "PG101", "--min-score", "80")
        self.assertEqual(code, 0)

    def test_only_rule(self) -> None:
        self._write("m.sql", "CREATE INDEX i ON t (a);\nSELECT * FROM orders;\n")
        code, out, _ = run_cli("scan", str(self.root / "m.sql"), "--only", "PG101", "--min-score", "0", "--format", "json")
        self.assertEqual(code, 0)
        fired = {item["rule_id"] for item in json.loads(out)["findings"]}
        self.assertEqual(fired, {"PG101"})

    def test_missing_path_returns_usage_error(self) -> None:
        code, _, err = run_cli("scan", str(self.root / "nope"))
        self.assertEqual(code, 2)
        self.assertIn("not found", err)

    def test_rules_listing_and_explain(self) -> None:
        code, out, _ = run_cli("rules")
        self.assertEqual(code, 0)
        self.assertIn("PG001", out)
        code, out, _ = run_cli("explain", "pg001")
        self.assertEqual(code, 0)
        self.assertIn("CONCURRENTLY", out)
        code, _, err = run_cli("explain", "PG999")
        self.assertEqual(code, 2)
        self.assertIn("unknown rule", err)

    def test_init_writes_config_then_refuses_overwrite(self) -> None:
        cwd = Path.cwd()
        try:
            import os

            os.chdir(self.root)
            code, _, _ = run_cli("init")
            self.assertEqual(code, 0)
            self.assertTrue((self.root / ".pgdoctor.toml").is_file())
            code, _, err = run_cli("init")
            self.assertEqual(code, 2)
            self.assertIn("already exists", err)
            code, _, _ = run_cli("init", "--force")
            self.assertEqual(code, 0)
        finally:
            os.chdir(cwd)

    def test_config_file_raises_threshold(self) -> None:
        self._write(".pgdoctor.toml", "[tool.pgdoctor]\nmin_score = 100\nignore_rules = ['PG101']\n")
        self._write("m.sql", "SELECT * FROM orders;\n")
        code, _, _ = run_cli("scan", str(self.root / "m.sql"), "--no-color")
        self.assertEqual(code, 0)

    def test_quiet_with_output_writes_valid_json(self) -> None:
        """--quiet must not poison a --output file: consumers parse that path."""
        self._write("m.sql", "SELECT * FROM orders;\n")
        out_file = self.root / "report.json"
        code, stdout, _ = run_cli(
            "scan", str(self.root / "m.sql"), "--format", "json",
            "--output", str(out_file), "--min-score", "0", "--quiet",
        )
        self.assertEqual(code, 0)
        payload = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertIn("findings", payload)
        self.assertIn("postgres-doctor:", stdout)

    def test_output_file(self) -> None:
        self._write("m.sql", "SELECT * FROM orders;\n")
        out_file = self.root / "report.json"
        code, _, _ = run_cli("scan", str(self.root / "m.sql"), "--format", "json", "--output", str(out_file), "--min-score", "0")
        self.assertEqual(code, 0)
        self.assertIn("PG101", out_file.read_text(encoding="utf-8"))


class TestDiscovery(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write(self, relative: str, content: str = "SELECT 1;") -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_recursive_discovery_skips_dependency_dirs(self) -> None:
        self._write("supabase/migrations/001.sql")
        self._write("node_modules/pkg/x.sql")
        self._write(".venv/lib/y.sql")
        files, _ = discover_sql_files(self.root)
        names = [item.display for item in files]
        self.assertEqual(names, ["supabase/migrations/001.sql"])
        self.assertEqual(files[0].orm, "supabase")

    def test_exclude_patterns(self) -> None:
        self._write("db/migrations/001.sql")
        self._write("db/migrations/generated/snap.sql")
        files, skipped = discover_sql_files(self.root, exclude=["**/generated/**"])
        self.assertEqual([item.display for item in files], ["db/migrations/001.sql"])
        self.assertIn("db/migrations/generated/snap.sql", skipped)

    def test_orm_detection(self) -> None:
        self._write("prisma/migrations/20240101_init/migration.sql")
        self._write("drizzle/0001_x.sql")
        detected = detect_orms(self.root)
        self.assertIn("prisma", detected)
        self.assertIn("drizzle", detected)

    def test_large_file_is_skipped(self) -> None:
        big = self.root / "huge.sql"
        big.write_text("SELECT 1;\n" * 800_000, encoding="utf-8")
        files, skipped = discover_sql_files(self.root)
        self.assertEqual(files, [])
        self.assertIn("huge.sql", skipped)


class TestConfig(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_defaults(self) -> None:
        config = load_config(start=self.root)
        self.assertEqual(config.min_score, 80)
        self.assertEqual(config.target_version, 16)
        self.assertTrue(config.is_rule_enabled("PG001"))

    def test_discovery_walks_up(self) -> None:
        (self.root / ".pgdoctor.toml").write_text("[tool.pgdoctor]\nmin_score = 95\n", encoding="utf-8")
        nested = self.root / "a" / "b"
        nested.mkdir(parents=True)
        self.assertEqual(find_config_file(nested), self.root / ".pgdoctor.toml")
        self.assertEqual(load_config(start=nested).min_score, 95)

    def test_invalid_toml_raises(self) -> None:
        bad = self.root / ".pgdoctor.toml"
        bad.write_text("min_score = = 90", encoding="utf-8")
        with self.assertRaises(ConfigError):
            load_config(start=self.root)

    def test_invalid_target_version_raises(self) -> None:
        bad = self.root / ".pgdoctor.toml"
        bad.write_text("[tool.pgdoctor]\ntarget_version = 9\n", encoding="utf-8")
        with self.assertRaises(ConfigError):
            load_config(start=self.root)

    def test_rule_filtering(self) -> None:
        config = Config(ignore_rules=["PG001"], only_rules=["PG001", "PG101"])
        self.assertFalse(config.is_rule_enabled("PG001"))
        self.assertTrue(config.is_rule_enabled("PG101"))
        self.assertFalse(config.is_rule_enabled("PG201"))


if __name__ == "__main__":
    unittest.main()
