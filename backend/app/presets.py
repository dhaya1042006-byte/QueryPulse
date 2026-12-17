from pydantic import BaseModel


class QueryPreset(BaseModel):
    id: str
    title: str
    tag: str
    description: str
    ddl: str
    query: str
    row_count: int = 100_000


PRESETS: list[QueryPreset] = [
    QueryPreset(
        id="ecommerce-orders",
        title="E-Commerce Orders (Composite ESR + Sort)",
        tag="Missing Composite Index",
        description="Multi-tenant order dashboard filtering by tenant + status + date range and sorting by total_amount DESC.",
        ddl="""CREATE TABLE orders (
    id BIGSERIAL PRIMARY KEY,
    tenant_id INT NOT NULL,
    customer_id INT NOT NULL,
    status VARCHAR(32) NOT NULL,
    total_amount NUMERIC(10, 2) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);""",
        query="""SELECT id, customer_id, total_amount, created_at
FROM orders
WHERE tenant_id = 42
  AND status = 'paid'
  AND created_at >= '2026-06-01'
ORDER BY total_amount DESC
LIMIT 50;""",
        row_count=120_000,
    ),
    QueryPreset(
        id="saas-join",
        title="SaaS Users & Events Join",
        tag="Join Bottleneck",
        description="Joins active pro users with high-volume product events without foreign-key or filter indexes.",
        ddl="""CREATE TABLE users (
    id BIGSERIAL PRIMARY KEY,
    email VARCHAR(120) NOT NULL,
    plan VARCHAR(32) NOT NULL,
    country VARCHAR(8) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE events (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id),
    event_type VARCHAR(32) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);""",
        query="""SELECT u.id, u.email, COUNT(e.id) AS checkout_count
FROM users u
JOIN events e ON e.user_id = u.id
WHERE u.plan = 'pro'
  AND e.event_type = 'checkout'
  AND e.created_at >= '2026-08-01'
GROUP BY u.id, u.email
ORDER BY checkout_count DESC
LIMIT 25;""",
        row_count=100_000,
    ),
    QueryPreset(
        id="non-sargable-date",
        title="Non-Sargable Date Function + Soft Delete",
        tag="Anti-Pattern Detector",
        description="Uses EXTRACT(YEAR FROM ...) which disables B-tree indexes, plus a soft-delete IS NULL filter.",
        ddl="""CREATE TABLE invoices (
    id BIGSERIAL PRIMARY KEY,
    account_id INT NOT NULL,
    status VARCHAR(24) NOT NULL,
    amount NUMERIC(10, 2) NOT NULL,
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL
);""",
        query="""SELECT id, amount, created_at
FROM invoices
WHERE account_id = 18
  AND deleted_at IS NULL
  AND EXTRACT(YEAR FROM created_at) = 2026
ORDER BY created_at DESC
LIMIT 40;""",
        row_count=120_000,
    ),
    QueryPreset(
        id="covering-index",
        title="Index-Only Scan (Covering INCLUDE)",
        tag="Zero Heap Fetches",
        description="Selects a narrow projection so an INCLUDE covering index eliminates table heap reads.",
        ddl="""CREATE TABLE transactions (
    id BIGSERIAL PRIMARY KEY,
    customer_id INT NOT NULL,
    status VARCHAR(24) NOT NULL,
    amount NUMERIC(10, 2) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);""",
        query="""SELECT status, amount
FROM transactions
WHERE customer_id = 250
  AND created_at >= '2026-01-01';""",
        row_count=120_000,
    ),
]
