"""Regression tests for false positives found by scanning real-world migrations.

Every case here was produced by running the analyser over the public Supabase
migration corpus (49 files). They are kept as tests because each one was a real
wrong answer, not a hypothetical.
"""

from __future__ import annotations

import unittest

from postgres_doctor.scanner import scan_sql_text


def fired(sql: str) -> set[str]:
    return {item.rule_id for item in scan_sql_text("r.sql", sql, min_score=0).findings}


class TestPG205GrantRoleNotSchema(unittest.TestCase):
    """`public` is overwhelmingly the schema name, not the PUBLIC pseudo-role."""

    def test_grant_on_public_schema_does_not_fire(self) -> None:
        self.assertNotIn("PG205", fired("GRANT SELECT ON TABLE public.tickets TO authenticated;"))

    def test_grant_update_column_list_does_not_fire(self) -> None:
        sql = "GRANT UPDATE (role) ON TABLE public.tickets TO authenticated;"
        self.assertNotIn("PG205", fired(sql))

    def test_grant_execute_on_function_does_not_fire(self) -> None:
        sql = "grant execute on function public.submit_feedback(int, text) to anon;"
        self.assertNotIn("PG205", fired(sql))

    def test_grant_to_public_still_fires(self) -> None:
        self.assertIn("PG205", fired("GRANT SELECT ON orders TO PUBLIC;"))

    def test_grant_to_public_in_role_list_still_fires(self) -> None:
        self.assertIn("PG205", fired("GRANT EXECUTE ON FUNCTION f() TO anon, PUBLIC;"))

    def test_revoke_from_public_is_not_a_grant(self) -> None:
        self.assertNotIn("PG205", fired("REVOKE ALL ON orders FROM PUBLIC;"))


class TestPG009ConstraintKinds(unittest.TestCase):
    """Only CHECK and FOREIGN KEY can be added NOT VALID."""

    def test_primary_key_does_not_fire(self) -> None:
        self.assertNotIn("PG009", fired("ALTER TABLE t ADD CONSTRAINT pkey PRIMARY KEY (id);"))

    def test_unique_does_not_fire(self) -> None:
        self.assertNotIn("PG009", fired("ALTER TABLE t ADD CONSTRAINT uq UNIQUE (email);"))

    def test_exclusion_does_not_fire(self) -> None:
        self.assertNotIn("PG009", fired("ALTER TABLE t ADD CONSTRAINT ex EXCLUDE USING gist (room WITH =);"))

    def test_check_fires(self) -> None:
        self.assertIn("PG009", fired("ALTER TABLE t ADD CONSTRAINT ck CHECK (x > 0);"))

    def test_foreign_key_fires(self) -> None:
        self.assertIn("PG009", fired("ALTER TABLE t ADD CONSTRAINT fk FOREIGN KEY (a) REFERENCES u (id);"))

    def test_check_with_not_valid_does_not_fire(self) -> None:
        self.assertNotIn("PG009", fired("ALTER TABLE t ADD CONSTRAINT ck CHECK (x > 0) NOT VALID;"))


class TestPG208CounterColumns(unittest.TestCase):
    """A counter that happens to contain 'token' is not a leaked credential."""

    def test_token_count_does_not_fire(self) -> None:
        self.assertNotIn("PG208", fired("CREATE TABLE t (id bigserial PRIMARY KEY, token_count int);"))

    def test_token_length_does_not_fire(self) -> None:
        self.assertNotIn("PG208", fired("CREATE TABLE t (id int PRIMARY KEY, token_length int);"))

    def test_api_key_still_fires(self) -> None:
        self.assertIn("PG208", fired("CREATE TABLE t (id int PRIMARY KEY, api_key text);"))

    def test_password_still_fires(self) -> None:
        self.assertIn("PG208", fired("CREATE TABLE t (id int PRIMARY KEY, password text);"))

    def test_password_hash_does_not_fire(self) -> None:
        self.assertNotIn("PG208", fired("CREATE TABLE t (id int PRIMARY KEY, password_hash text);"))


class TestVendorSchemas(unittest.TestCase):
    """Supabase owns auth/storage/realtime; their tables are not ours to police."""

    def test_auth_users_is_not_flagged_for_rls(self) -> None:
        sql = (
            "CREATE TABLE auth.users (\n"
            "    instance_id uuid,\n"
            "    id uuid NOT NULL,\n"
            "    email varchar(255),\n"
            "    encrypted_password varchar(255),\n"
            "    confirmation_token varchar(255)\n"
            ");\n"
        )
        rules = fired(sql)
        self.assertNotIn("PG201", rules)
        self.assertNotIn("PG208", rules)

    def test_storage_objects_is_not_flagged(self) -> None:
        sql = "CREATE TABLE storage.objects (id uuid NOT NULL, bucket_id text, secret_token text);"
        rules = fired(sql)
        self.assertNotIn("PG201", rules)
        self.assertNotIn("PG208", rules)

    def test_our_own_schema_is_still_policed(self) -> None:
        sql = "CREATE TABLE public.accounts (id uuid NOT NULL, tenant_id uuid NOT NULL, api_key text);"
        rules = fired(sql)
        self.assertIn("PG201", rules)
        self.assertIn("PG208", rules)


class TestFunctionHeaders(unittest.TestCase):
    """PG206 must read the attribute clause, not the function body."""

    def test_pgtap_style_function_without_definer_does_not_fire(self) -> None:
        sql = (
            "create or replace function public.f(p text) returns table (u text)\n"
            "language plpgsql as $$\n"
            "begin\n"
            "  return query select p;\n"
            "end;\n"
            "$$;\n"
        )
        self.assertNotIn("PG206", fired(sql))

    def test_definer_with_search_path_does_not_fire(self) -> None:
        sql = (
            "create or replace function public.f() returns int\n"
            "language sql security definer set search_path = pg_catalog, public\n"
            "as $$ select 1 $$;\n"
        )
        self.assertNotIn("PG206", fired(sql))

    def test_definer_without_search_path_fires(self) -> None:
        sql = (
            "create or replace function pgbouncer.get_auth(p text) returns table (u text, p text)\n"
            "language plpgsql security definer\n"
            "as $$ begin return query select p; end; $$;\n"
        )
        self.assertIn("PG206", fired(sql))

    def test_table_like_inherits_its_key(self) -> None:
        sql = "CREATE TABLE archive.orders (LIKE public.orders INCLUDING ALL);"
        self.assertNotIn("PG014", fired(sql))


class TestPgTapAssertions(unittest.TestCase):
    """Assertion suites are dozens of one-line SELECTs by design."""

    def test_pgtap_privilege_assertions_are_not_an_n_plus_one(self) -> None:
        sql = (
            "SELECT database_privs_are('postgres', 'postgres', ARRAY['CONNECT']);\n"
            "SELECT schema_privs_are('public', 'postgres', array['CREATE', 'USAGE']);\n"
            "SELECT schema_privs_are('public', 'anon', array['USAGE']);\n"
            "SELECT schema_privs_are('public', 'authenticated', array['USAGE']);\n"
            "SELECT schema_privs_are('public', 'service_role', array['USAGE']);\n"
            "SELECT table_owner_is('test_priv', 'postgres');\n"
            "SELECT table_privs_are('test_priv', 'anon', array['SELECT']);\n"
        )
        self.assertNotIn("PG107", fired(sql))

    def test_real_loop_still_fires(self) -> None:
        sql = "\n".join(f"SELECT * FROM orders WHERE id = {n} LIMIT 1;" for n in range(1, 9))
        self.assertIn("PG107", fired(sql))


class TestPG004MetadataOnlyAlter(unittest.TestCase):
    """A catalog-only ALTER returns instantly; a lock_timeout demand there is noise."""

    def test_enable_rls_does_not_need_a_lock_timeout(self) -> None:
        self.assertNotIn("PG004", fired("alter table t enable row level security;"))

    def test_owner_change_does_not_need_a_lock_timeout(self) -> None:
        self.assertNotIn("PG004", fired("alter table t owner to app_owner;"))

    def test_storage_parameters_do_not_need_a_lock_timeout(self) -> None:
        self.assertNotIn("PG004", fired("alter table t set (fillfactor = 70);"))

    def test_rename_does_not_need_a_lock_timeout(self) -> None:
        self.assertNotIn("PG004", fired("alter table t rename to orders_v2;"))

    def test_add_column_still_needs_a_lock_timeout(self) -> None:
        self.assertIn("PG004", fired("alter table t add column x int;"))

    def test_set_not_null_still_needs_a_lock_timeout(self) -> None:
        self.assertIn("PG004", fired("alter table t alter column a set not null;"))

    def test_column_type_change_still_needs_a_lock_timeout(self) -> None:
        self.assertIn("PG004", fired("alter table t alter column a type bigint;"))

    def test_setting_a_lock_timeout_silences_the_file(self) -> None:
        sql = "SET lock_timeout = '3s';\nalter table t add column x int;"
        self.assertNotIn("PG004", fired(sql))


class TestSupabaseShapes(unittest.TestCase):
    """Whole-file shapes taken from the Supabase migration corpus."""

    def test_vector_table_migration(self) -> None:
        sql = (
            "create extension if not exists vector with schema public;\n"
            "create table \"public\".\"page\" (\n"
            "  id bigserial primary key,\n"
            "  path text not null unique,\n"
            "  meta jsonb\n"
            ");\n"
            "create table \"public\".\"page_section\" (\n"
            "  id bigserial primary key,\n"
            "  page_id bigint not null references public.page on delete cascade,\n"
            "  content text,\n"
            "  token_count int,\n"
            "  embedding vector(1536)\n"
            ");\n"
        )
        rules = fired(sql)
        self.assertNotIn("PG208", rules)
        self.assertNotIn("PG014", rules)
        self.assertNotIn("PG205", rules)
        # The unindexed foreign key is a genuine finding here.
        self.assertIn("PG010", rules)

    def test_remote_schema_policy_dump(self) -> None:
        sql = (
            'alter table "public"."page" enable row level security;\n'
            'create policy "Enable read access for anon and authenticated"\n'
            'on "public"."page"\n'
            "as permissive\n"
            "for select\n"
            "to anon, authenticated\n"
            "using (true);\n"
        )
        rules = fired(sql)
        # USING (true) on a SELECT-only permissive policy is intentional for a
        # public catalogue; PG204 stays as a warning but PG202 must not fire.
        self.assertNotIn("PG202", rules)
        self.assertNotIn("PG205", rules)

    def test_gin_index_fts(self) -> None:
        sql = "create index fts_search_index on page_section using gin(fts_tokens);"
        self.assertIn("PG001", fired(sql))

    def test_tsvector_columns_are_not_secrets(self) -> None:
        sql = (
            'create table "public"."page_nimbus" (\n'
            "  id bigint primary key generated always as identity,\n"
            "  fts_tokens tsvector,\n"
            "  title_tokens tsvector,\n"
            "  content text\n"
            ");\n"
        )
        self.assertNotIn("PG208", fired(sql))

    def test_public_read_policy_is_not_a_write_hole(self) -> None:
        sql = (
            'create policy "Allow public read access"\n'
            'on "public"."launch_weeks"\n'
            "as PERMISSIVE\n"
            "for select\n"
            "using ( true );\n"
        )
        self.assertNotIn("PG204", fired(sql))

    def test_wide_open_write_policy_still_fires(self) -> None:
        sql = "create policy p on public.orders for update using (true) with check (true);"
        self.assertIn("PG204", fired(sql))

    def test_public_insert_only_policy_does_not_fire(self) -> None:
        """`for insert to public with check (true)` adds rows, it does not leak them."""
        sql = (
            'create policy "Anyone can insert feedback"\n'
            "on feedback\n"
            "as permissive for insert\n"
            "to public\n"
            "with check (true);\n"
        )
        self.assertNotIn("PG204", fired(sql))

    def test_update_policy_with_true_check_still_fires(self) -> None:
        sql = "create policy p on orders for update using (true) with check (true);"
        self.assertIn("PG204", fired(sql))

    def test_for_all_policy_still_fires(self) -> None:
        self.assertIn("PG204", fired("create policy p on orders for all using (true);"))

    def test_tenant_table_select_true_still_fires(self) -> None:
        sql = (
            "create table public.invoices (id uuid primary key, tenant_id uuid not null);\n"
            "create policy p on public.invoices for select using (true);\n"
        )
        self.assertIn("PG204", fired(sql))


if __name__ == "__main__":
    unittest.main()
