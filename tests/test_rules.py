"""Golden corpus: every rule must fire on its positive fixture and stay silent on its negative twin.

This is the anti-false-positive contract from the roadmap: the same statement
shape, once fixed, must score 100.
"""

from __future__ import annotations

import unittest

from postgres_doctor.config import Config
from postgres_doctor.scanner import scan_sql_text

_CASES: list[tuple[str, str, str]] = [
    # (rule id, unsafe sql, safe sql)
    (
        "PG001",
        "CREATE INDEX idx_orders_user ON orders (user_id);",
        "CREATE INDEX CONCURRENTLY idx_orders_user ON orders (user_id);",
    ),
    (
        "PG002",
        "ALTER TABLE orders ADD COLUMN tenant_id uuid NOT NULL;",
        "ALTER TABLE orders ADD COLUMN tenant_id uuid DEFAULT '00000000-0000-0000-0000-000000000000' NOT NULL;",
    ),
    (
        "PG003",
        "BEGIN; CREATE INDEX CONCURRENTLY idx ON orders (id); COMMIT;",
        "CREATE INDEX CONCURRENTLY idx ON orders (id);",
    ),
    (
        "PG004",
        "ALTER TABLE orders ADD COLUMN note text;",
        "SET lock_timeout = '3s'; ALTER TABLE orders ADD COLUMN note text;",
    ),
    (
        "PG005",
        "DROP TABLE legacy_orders;",
        "ALTER TABLE orders RENAME TO orders_v2;",
    ),
    (
        "PG006",
        "ALTER TABLE orders ADD COLUMN ref uuid DEFAULT gen_random_uuid() NOT NULL;",
        "ALTER TABLE orders ADD COLUMN ref uuid DEFAULT '00000000-0000-0000-0000-000000000000' NOT NULL;",
    ),
    (
        "PG007",
        "ALTER TABLE orders ALTER COLUMN total TYPE numeric(12,2);",
        "ALTER TABLE orders ADD COLUMN total_v2 numeric(12,2);",
    ),
    (
        "PG008",
        "CREATE INDEX CONCURRENTLY idx_a ON t (a);\nCREATE INDEX CONCURRENTLY idx_b ON t (b);",
        "CREATE INDEX CONCURRENTLY idx_a ON t (a);\nSELECT 1;",
    ),
    (
        "PG009",
        "ALTER TABLE orders ADD CONSTRAINT ck_total CHECK (total >= 0);",
        "ALTER TABLE orders ADD CONSTRAINT ck_total CHECK (total >= 0) NOT VALID;",
    ),
    (
        "PG011",
        "ALTER TYPE order_state ADD VALUE 'refunded';",
        "ALTER TYPE order_state RENAME VALUE 'refunded' TO 'refund_pending';",
    ),
    (
        "PG012",
        "VACUUM FULL orders;",
        "VACUUM (ANALYZE) orders;",
    ),
    (
        "PG013",
        "ALTER TABLE orders ADD COLUMN archived boolean;\nUPDATE orders SET archived = false;",
        "ALTER TABLE orders ADD COLUMN archived boolean DEFAULT false;",
    ),
    (
        "PG014",
        "CREATE TABLE audit_log (id uuid, note text);",
        "CREATE TABLE audit_log (id uuid PRIMARY KEY, note text);",
    ),
    (
        "PG015",
        "ALTER TABLE orders ADD CONSTRAINT ck_total CHECK (total >= 0) NOT VALID;",
        "ALTER TABLE orders ADD CONSTRAINT ck_total CHECK (total >= 0) NOT VALID;\nALTER TABLE orders VALIDATE CONSTRAINT ck_total;",
    ),
    (
        "PG101",
        "SELECT * FROM orders;",
        "SELECT id, total FROM orders;",
    ),
    (
        "PG102",
        "DELETE FROM orders;",
        "DELETE FROM orders WHERE created_at < now() - interval '90 days';",
    ),
    (
        "PG103",
        "SELECT id FROM orders WHERE email LIKE '%@example.com';",
        "SELECT id FROM orders WHERE email LIKE 'bob@example.com%';",
    ),
    (
        "PG104",
        "SELECT id FROM orders ORDER BY created_at;",
        "SELECT id FROM orders ORDER BY created_at LIMIT 50;",
    ),
    (
        "PG105",
        "SELECT id FROM orders WHERE id NOT IN (SELECT order_id FROM refunds);",
        "SELECT id FROM orders o WHERE NOT EXISTS (SELECT 1 FROM refunds r WHERE r.order_id = o.id);",
    ),
    (
        "PG106",
        "SELECT id FROM orders WHERE lower(email) = 'a@b.c';",
        "SELECT id FROM orders WHERE email = 'a@b.c';",
    ),
    (
        "PG108",
        "SELECT * FROM a, b;",
        "SELECT 1 FROM a JOIN b ON b.a_id = a.id;",
    ),
    (
        "PG110",
        "SELECT DISTINCT o.id FROM orders o JOIN refunds r ON r.order_id = o.id;",
        "SELECT o.id FROM orders o;",
    ),
    (
        "PG201",
        "CREATE TABLE invoices (id uuid primary key, tenant_id uuid not null);",
        "CREATE TABLE invoices (id uuid primary key, tenant_id uuid not null);\nALTER TABLE invoices ENABLE ROW LEVEL SECURITY;",
    ),
    (
        "PG202",
        "CREATE POLICY p ON orders FOR UPDATE USING (tenant_id = current_setting('app.tenant_id')::uuid);",
        "CREATE POLICY p ON orders FOR UPDATE USING (tenant_id = current_setting('app.tenant_id')::uuid) WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid);",
    ),
    (
        "PG204",
        "CREATE POLICY p ON orders USING (true);",
        "CREATE POLICY p ON orders USING (tenant_id = current_setting('app.tenant_id')::uuid);",
    ),
    (
        "PG205",
        "GRANT SELECT ON orders TO PUBLIC;",
        "GRANT SELECT ON orders TO app_reader;",
    ),
    (
        "PG206",
        "CREATE FUNCTION f() RETURNS int LANGUAGE sql SECURITY DEFINER AS $$ SELECT 1 $$;",
        "CREATE FUNCTION f() RETURNS int LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$ SELECT 1 $$;",
    ),
]


class TestRuleGoldenCorpus(unittest.TestCase):
    def test_each_rule_fires_and_its_fix_silences_it(self) -> None:
        """Positive fixture triggers the rule; the fixed twin no longer does.

        Other rules may still comment on the fixed snippet (a bare ALTER TABLE
        always lacks a lock_timeout, for example), so the contract asserted here
        is per-rule: the rule under test must stop firing.
        """
        config = Config(min_score=80)
        for rule_id, unsafe, safe in _CASES:
            with self.subTest(rule=rule_id, case="unsafe"):
                report = scan_sql_text("fixture.sql", unsafe, min_score=80, config=config)
                fired = {item.rule_id for item in report.findings}
                self.assertIn(rule_id, fired, f"{rule_id} did not fire on: {unsafe}")

            with self.subTest(rule=rule_id, case="safe"):
                report = scan_sql_text("fixture.sql", safe, min_score=80, config=config)
                fired = {item.rule_id for item in report.findings}
                self.assertNotIn(
                    rule_id,
                    fired,
                    f"{rule_id} still fires on its own fix: {safe}",
                )
                self.assertGreaterEqual(report.score, 60)

    def test_remediated_migration_scores_100(self) -> None:
        """The full unsafe fixture, rewritten correctly, must be flawless."""
        fixed = (
            "SET lock_timeout = '3s';\n"
            "SET statement_timeout = '0';\n"
            "CREATE TABLE orders (\n"
            "  id uuid PRIMARY KEY,\n"
            "  user_id uuid NOT NULL,\n"
            "  tenant_id uuid NOT NULL\n"
            ");\n"
            "ALTER TABLE orders ENABLE ROW LEVEL SECURITY;\n"
            "ALTER TABLE orders FORCE ROW LEVEL SECURITY;\n"
            "CREATE POLICY tenant_isolation ON orders\n"
            "  USING (tenant_id = current_setting('app.tenant_id')::uuid)\n"
            "  WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid);\n"
            "CREATE INDEX CONCURRENTLY idx_orders_user ON orders (user_id);\n"
            "SELECT id, user_id FROM orders WHERE user_id = $1 LIMIT 1;\n"
        )
        report = scan_sql_text("fixed.sql", fixed, min_score=80)
        self.assertEqual({item.rule_id for item in report.findings}, set())
        self.assertEqual(report.score, 100)

    def test_comments_and_string_literals_never_trigger(self) -> None:
        sql = (
            "-- CREATE INDEX idx ON orders (id);\n"
            "/* DROP TABLE orders; /* nested */ SELECT * FROM orders; */\n"
            "INSERT INTO audit (note) VALUES ('CREATE INDEX x ON y (z)');\n"
            "SELECT note FROM audit WHERE id = 1;\n"
        )
        report = scan_sql_text("clean.sql", sql, min_score=80)
        self.assertEqual(report.findings, [])
        self.assertEqual(report.score, 100)

    def test_dollar_quoted_function_body_is_opaque(self) -> None:
        sql = (
            "CREATE FUNCTION bump() RETURNS void LANGUAGE plpgsql AS $$\n"
            "BEGIN\n"
            "  SELECT * FROM orders;\n"
            "END\n"
            "$$;\n"
        )
        report = scan_sql_text("fn.sql", sql, min_score=80)
        self.assertEqual(report.findings, [])


if __name__ == "__main__":
    unittest.main()
