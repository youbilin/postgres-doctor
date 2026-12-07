-- Demo: the migration an AI agent writes when it only tested against an empty
-- local database. Run `postgres-doctor scan demo` to see it scored.
--
-- Expected findings: PG001, PG002, PG004, PG101, PG201.

CREATE TABLE customers (
  id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL,
  email text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX idx_customers_email ON customers (email);

ALTER TABLE customers ADD COLUMN plan text NOT NULL;

SELECT * FROM customers;
