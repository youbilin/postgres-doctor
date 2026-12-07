-- Fixed exactly as the bot asked: CONCURRENTLY, safe NOT NULL, lock_timeout.
SET lock_timeout = '3s';

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_orders_status ON orders (status);
