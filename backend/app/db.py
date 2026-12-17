import json
import re
from typing import Any
import urllib.error
import urllib.request

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import settings

SCHEMA_NAME_RE = re.compile(r"^sandbox_[a-f0-9]{12,16}$")

_admin_pool: ConnectionPool | None = None
_reader_pool: ConnectionPool | None = None


class DatabaseExecutionError(RuntimeError):
    """Raised when sandbox DB execution fails."""


def validate_schema_name(schema_name: str) -> str:
    """Ensure schema name strictly matches our generated sandbox pattern."""
    if not SCHEMA_NAME_RE.match(schema_name):
        raise ValueError(f"Invalid sandbox schema name: {schema_name}")
    return schema_name


def _pglite_request(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"{settings.pglite_bridge_url.rstrip('/')}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method="GET" if payload is None else "POST",
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        try:
            detail = json.loads(body).get("detail", body)
        except Exception:
            detail = body
        raise DatabaseExecutionError(detail) from exc
    except urllib.error.URLError as exc:
        raise DatabaseExecutionError(
            f"Embedded PGlite bridge unreachable at {settings.pglite_bridge_url}: {exc.reason}"
        ) from exc


def init_pools() -> None:
    """Initialize PostgreSQL connection pools when using external Postgres backend."""
    if settings.db_backend != "postgres":
        return
    global _admin_pool, _reader_pool
    if _admin_pool is None:
        _admin_pool = ConnectionPool(
            conninfo=settings.admin_database_url,
            min_size=1,
            max_size=6,
            kwargs={"autocommit": False},
        )
    if _reader_pool is None:
        _reader_pool = ConnectionPool(
            conninfo=settings.sandbox_database_url,
            min_size=1,
            max_size=6,
            kwargs={"autocommit": False},
        )


def close_pools() -> None:
    """Close PostgreSQL connection pools on application shutdown."""
    global _admin_pool, _reader_pool
    if _admin_pool is not None:
        _admin_pool.close()
        _admin_pool = None
    if _reader_pool is not None:
        _reader_pool.close()
        _reader_pool = None


def check_health() -> str:
    if settings.db_backend == "pglite":
        res = _pglite_request("/health")
        return str(res.get("engine", "pglite"))
    if _admin_pool is None:
        init_pools()
    assert _admin_pool is not None
    with _admin_pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
    return "postgres"


def admin_exec(sql: str) -> None:
    """Execute DDL or maintenance SQL statements in admin context."""
    if settings.db_backend == "pglite":
        _pglite_request("/exec", {"sql": sql})
        return
    if _admin_pool is None:
        init_pools()
    assert _admin_pool is not None
    with _admin_pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()


def admin_query(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    """Run a parameterized query in admin context and return dict rows."""
    if settings.db_backend == "pglite":
        res = _pglite_request("/query", {"sql": sql, "params": params or []})
        return list(res.get("rows") or [])
    if _admin_pool is None:
        init_pools()
    assert _admin_pool is not None
    with _admin_pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, params or ())
            return list(cur.fetchall())


def copy_tsv_rows(schema_name: str, table_name: str, columns: list[str], tsv_data: str) -> None:
    """Bulk-load tab-delimited rows via PostgreSQL COPY."""
    validate_schema_name(schema_name)
    qualified = f"{schema_name}.{table_name}"
    if settings.db_backend == "pglite":
        _pglite_request(
            "/copy",
            {"qualified_table": qualified, "columns": columns, "tsv": tsv_data},
        )
        return
    if _admin_pool is None:
        init_pools()
    assert _admin_pool is not None
    col_list = ", ".join(columns)
    with _admin_pool.connection() as conn:
        with conn.cursor() as cur:
            with cur.copy(f"COPY {qualified} ({col_list}) FROM STDIN") as copy:
                copy.write(tsv_data.encode("utf-8"))
        conn.commit()


def run_explain_json(schema_name: str, query_sql: str) -> dict[str, Any]:
    """Run EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) in a read-only sandbox transaction."""
    validate_schema_name(schema_name)
    clean_sql = query_sql.strip().rstrip(";")

    if settings.db_backend == "pglite":
        res = _pglite_request(
            "/explain",
            {
                "schema_name": schema_name,
                "query_sql": clean_sql,
                "statement_timeout_ms": settings.statement_timeout_ms,
                "temp_file_limit": settings.temp_file_limit,
            },
        )
        plan = res.get("plan")
        if not plan:
            raise DatabaseExecutionError("PostgreSQL EXPLAIN returned no output.")
        return plan

    if _reader_pool is None:
        init_pools()
    assert _reader_pool is not None
    with _reader_pool.connection() as conn:
        try:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("BEGIN READ ONLY")
                cur.execute(f"SET LOCAL search_path TO {schema_name}")
                cur.execute(f"SET LOCAL statement_timeout = '{settings.statement_timeout_ms}ms'")
                cur.execute(f"SET LOCAL lock_timeout = '{settings.lock_timeout_ms}ms'")
                cur.execute(f"SET LOCAL temp_file_limit = '{settings.temp_file_limit}'")
                cur.execute(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {clean_sql}")
                row = cur.fetchone()
                if row is None:
                    raise DatabaseExecutionError("PostgreSQL EXPLAIN returned no output.")
                payload = next(iter(row.values()))
                return payload[0]
        finally:
            conn.rollback()


def ensure_sandbox_role_grants(schema_name: str) -> None:
    """Grant read-only access on the ephemeral schema to sandbox_reader."""
    validate_schema_name(schema_name)
    admin_exec(
        f"GRANT USAGE ON SCHEMA {schema_name} TO sandbox_reader; "
        f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema_name} TO sandbox_reader;"
    )


def admin_vacuum_analyze(schema_name: str, table_name: str) -> None:
    """Run VACUUM ANALYZE outside any transaction block to update visibility map & stats."""
    validate_schema_name(schema_name)
    safe_tbl = re.sub(r"[^a-zA-Z0-9_]", "", table_name)
    sql = f"VACUUM ANALYZE {schema_name}.{safe_tbl}"
    if settings.db_backend == "pglite":
        _pglite_request("/exec", {"sql": sql})
        return
    with psycopg.connect(settings.admin_database_url, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)


def fetch_column_distinct_counts(schema_name: str, connection_url: str | None = None) -> dict[tuple[str, str], float]:
    """Read estimated distinct counts per (table, column) from pg_stats."""
    sql = f"""
        SELECT
            s.tablename,
            s.attname,
            s.n_distinct,
            GREATEST(c.reltuples, 1)::float AS row_est
        FROM pg_stats s
        JOIN pg_namespace n ON n.nspname = s.schemaname
        JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = s.tablename
        WHERE s.schemaname = '{schema_name}'
    """
    if connection_url is not None:
        try:
            with psycopg.connect(connection_url, connect_timeout=5, row_factory=dict_row) as conn:
                with conn.cursor() as cur:
                    cur.execute("BEGIN READ ONLY")
                    cur.execute(sql)
                    rows = list(cur.fetchall())
                conn.rollback()
        except psycopg.Error:
            return {}
    else:
        validate_schema_name(schema_name)
        rows = admin_query(sql)

    out: dict[tuple[str, str], float] = {}
    for r in rows:
        tname = str(r["tablename"]).lower()
        cname = str(r["attname"]).lower()
        n_dist = float(r["n_distinct"] or 0.0)
        row_est = float(r["row_est"] or 1.0)
        est_distinct = abs(n_dist) * row_est if n_dist < 0 else n_dist
        out[(tname, cname)] = max(1.0, est_distinct)
    return out


def cleanup_stale_sandboxes() -> int:
    """Drop ephemeral sandbox schemas older than the configured TTL."""
    rows = admin_query(
        """
        SELECT nspname
        FROM pg_namespace
        WHERE nspname LIKE 'sandbox_%'
          AND obj_description(oid, 'pg_namespace') IS NOT NULL
          AND (obj_description(oid, 'pg_namespace')::timestamptz)
              < NOW() - make_interval(mins => $1)
        """
        if settings.db_backend == "pglite"
        else """
        SELECT nspname
        FROM pg_namespace
        WHERE nspname LIKE 'sandbox_%'
          AND obj_description(oid, 'pg_namespace') IS NOT NULL
          AND (obj_description(oid, 'pg_namespace')::timestamptz)
              < NOW() - make_interval(mins => %s)
        """,
        [settings.sandbox_ttl_minutes],
    )
    dropped = 0
    for row in rows:
        schema_name = str(row["nspname"])
        if SCHEMA_NAME_RE.match(schema_name):
            admin_exec(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE;")
            dropped += 1
    return dropped
