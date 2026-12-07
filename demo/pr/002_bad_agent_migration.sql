-- Deliberately unsafe: this PR must be blocked by postgres-doctor in CI.
CREATE INDEX idx_orders_status ON orders (status);
ALTER TABLE orders ADD COLUMN archived_at timestamptz NOT NULL;
