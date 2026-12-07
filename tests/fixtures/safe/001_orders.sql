-- Postgres Doctor: fully remediated counterpart of unsafe_migration.sql.
-- Each CONCURRENTLY statement lives in its own file, policies are complete and
-- every ALTER TABLE is preceded by a lock_timeout. This file must score 100/100.

SET lock_timeout = '3s';
SET statement_timeout = '0';

CREATE TABLE IF NOT EXISTS orders (
  id uuid PRIMARY KEY,
  user_id uuid NOT NULL,
  tenant_id uuid NOT NULL,
  total numeric(12, 2),
  created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE orders FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON orders
  USING (tenant_id = current_setting('app.tenant_id')::uuid)
  WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid);

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_orders_user_id ON orders (user_id);

SELECT id, user_id, tenant_id, total, created_at
FROM orders
WHERE tenant_id = current_setting('app.tenant_id')::uuid
  AND created_at > now() - interval '30 days'
ORDER BY created_at DESC
LIMIT 100;
