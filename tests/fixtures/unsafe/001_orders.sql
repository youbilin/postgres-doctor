-- Postgres Doctor: deliberately unsafe AI-generated migrations.
-- This file is the canonical "before" fixture and must never score above 50.

CREATE TABLE orders (
  id uuid PRIMARY KEY,
  user_id uuid NOT NULL,
  total numeric(12, 2)
);

CREATE INDEX idx_orders_user_id ON orders (user_id);

ALTER TABLE orders ADD COLUMN tenant_id uuid NOT NULL;

CREATE TABLE invoices (
  id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL,
  password_hash text,
  api_key text
);

DROP TABLE legacy_orders;

ALTER TABLE orders ALTER COLUMN total TYPE numeric(14, 4);

GRANT SELECT ON orders TO PUBLIC;

SELECT * FROM orders ORDER BY created_at;

UPDATE orders SET total = 0;

DELETE FROM orders;

SELECT id FROM orders WHERE lower(email) = 'ceo@example.com';

BEGIN;
CREATE INDEX CONCURRENTLY idx_orders_created ON orders (created_at);
COMMIT;

ALTER TABLE invoices ADD CONSTRAINT fk_invoices_order
  FOREIGN KEY (order_id) REFERENCES orders (id);
