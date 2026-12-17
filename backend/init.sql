-- Least-privilege role for executing user SELECT queries in EXPLAIN ANALYZE
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sandbox_reader') THEN
        CREATE ROLE sandbox_reader WITH LOGIN PASSWORD 'sandbox_reader_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
END
$$;

REVOKE ALL ON SCHEMA public FROM sandbox_reader;
