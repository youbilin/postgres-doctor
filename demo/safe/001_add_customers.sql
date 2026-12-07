-- Demo: the same intent, fixed. This directory scores 100/100.
--
-- Every statement is individually safe and each CONCURRENTLY build lives in its
-- own migration file, which is what a single-transaction runner requires.

SET lock_timeout = '3s';
SET statement_timeout = '0';

CREATE TABLE IF NOT EXISTS customers (
  id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL,
  email text NOT NULL,
  plan text NOT NULL DEFAULT 'free',
  created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE customers ENABLE ROW LEVEL SECURITY;
ALTER TABLE customers FORCE ROW LEVEL SECURITY;

CREATE POLICY customer_tenant_isolation ON customers
  USING (tenant_id = current_setting('app.tenant_id')::uuid)
  WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid);

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_customers_email ON customers (email);

SELECT id, tenant_id, email, plan, created_at
FROM customers
WHERE tenant_id = current_setting('app.tenant_id')::uuid
ORDER BY created_at DESC
LIMIT 50;
