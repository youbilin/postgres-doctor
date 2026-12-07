-- Deliberately unsafe AI-generated migration fixture for testing
CREATE TABLE orders (
  id UUID PRIMARY KEY,
  user_id UUID NOT NULL
);

CREATE INDEX idx_orders_user_id ON orders (user_id);

ALTER TABLE orders ADD COLUMN tenant_id UUID NOT NULL;

SELECT * FROM orders;
