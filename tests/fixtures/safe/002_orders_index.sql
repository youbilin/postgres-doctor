-- Second remediated migration: one more CONCURRENTLY build, alone in its file.
SET lock_timeout = '3s';

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_orders_tenant_created
  ON orders (tenant_id, created_at DESC);
