import re
from typing import Any
from urllib.parse import urlparse

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.config import settings
from app.db import DatabaseExecutionError, admin_query, validate_schema_name
from app.security import ColumnMeta, TableMeta


class IntrospectedColumn(BaseModel):
    name: str
    data_type: str
    nullable: bool
    is_primary_key: bool


class IntrospectedIndex(BaseModel):
    name: str
    definition: str


class IntrospectedTable(BaseModel):
    schema_name: str
    name: str
    row_estimate: int
    columns: list[IntrospectedColumn]
    indexes: list[IntrospectedIndex]


class SchemaCatalog(BaseModel):
    schema_name: str
    database_engine: str
    has_hypopg: bool = False
    tables: list[IntrospectedTable]
    generated_ddl: str


SAFE_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")


def validate_external_postgres_url(connection_url: str) -> str:
    url = connection_url.strip()
    if not url:
        raise DatabaseExecutionError("Connection URL cannot be empty.")
    parsed = urlparse(url)
    if parsed.scheme not in {"postgresql", "postgres"}:
        raise DatabaseExecutionError(
            "Connection URL must start with postgresql:// or postgres://"
        )
    if not parsed.hostname:
        raise DatabaseExecutionError("Connection URL must include a valid hostname.")
    return url


def _query_external(url: str, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    validate_external_postgres_url(url)
    try:
        with psycopg.connect(url, connect_timeout=5, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute("BEGIN READ ONLY")
                cur.execute(f"SET LOCAL statement_timeout = '{settings.statement_timeout_ms}ms'")
                cur.execute(sql, params)
                rows = list(cur.fetchall())
            conn.rollback()
            return rows
    except psycopg.Error as exc:
        raise DatabaseExecutionError(f"PostgreSQL connection error: {exc}") from exc


def run_external_explain(url: str, target_schema: str, query_sql: str) -> dict[str, Any]:
    """Execute EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) on an external DB inside READ ONLY."""
    validate_external_postgres_url(url)
    clean_sql = query_sql.strip().rstrip(";")
    try:
        with psycopg.connect(url, connect_timeout=5, row_factory=dict_row) as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute("BEGIN READ ONLY")
                    if target_schema and target_schema != "public":
                        if not SAFE_IDENT_RE.match(target_schema):
                            raise DatabaseExecutionError("Invalid target schema name.")
                        cur.execute(f"SET LOCAL search_path TO {target_schema}, public")
                    cur.execute(
                        f"SET LOCAL statement_timeout = '{settings.statement_timeout_ms}ms'"
                    )
                    cur.execute(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {clean_sql}")
                    row = cur.fetchone()
                    if not row:
                        raise DatabaseExecutionError("PostgreSQL EXPLAIN returned no output.")
                    payload = next(iter(row.values()))
                    return payload[0]
            finally:
                conn.rollback()
    except psycopg.Error as exc:
        raise DatabaseExecutionError(f"External query execution error: {exc}") from exc


def _build_ddl_from_tables(tables: list[IntrospectedTable]) -> str:
    blocks: list[str] = []
    for t in tables:
        col_lines: list[str] = []
        for c in t.columns:
            parts = [f"    {c.name} {c.data_type}"]
            if c.is_primary_key:
                parts.append("PRIMARY KEY")
            elif not c.nullable:
                parts.append("NOT NULL")
            col_lines.append(" ".join(parts))
        blocks.append(f"CREATE TABLE {t.name} (\n" + ",\n".join(col_lines) + "\n);")
    return "\n\n".join(blocks)


def introspect_schema(
    *,
    schema_name: str = "public",
    connection_url: str | None = None,
) -> SchemaCatalog:
    """Introspect tables, columns, row estimates, and existing indexes from a live DB."""
    if connection_url is None:
        validate_schema_name(schema_name)

    def run_q(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        if connection_url is not None:
            return _query_external(connection_url, sql, params)
        query_sql = sql.replace("%s", "$1") if settings.db_backend == "pglite" else sql
        return admin_query(query_sql, list(params))

    tables_rows = run_q(
        """
        SELECT
            c.relname AS table_name,
            GREATEST(c.reltuples, 0)::bigint AS row_estimate
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s
          AND c.relkind IN ('r', 'p')
        ORDER BY c.relname
        """,
        (schema_name,),
    )

    cols_rows = run_q(
        """
        SELECT
            c.relname AS table_name,
            a.attname AS column_name,
            pg_catalog.format_type(a.atttypid, a.atttypmod) AS data_type,
            NOT a.attnotnull AS is_nullable,
            COALESCE(i.indisprimary, false) AS is_primary_key
        FROM pg_attribute a
        JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        LEFT JOIN pg_index i
          ON i.indrelid = c.oid
         AND i.indisprimary
         AND a.attnum = ANY(i.indkey)
        WHERE n.nspname = %s
          AND c.relkind IN ('r', 'p')
          AND a.attnum > 0
          AND NOT a.attisdropped
        ORDER BY c.relname, a.attnum
        """,
        (schema_name,),
    )

    idx_rows = run_q(
        """
        SELECT
            tablename AS table_name,
            indexname AS index_name,
            indexdef AS index_def
        FROM pg_indexes
        WHERE schemaname = %s
        ORDER BY tablename, indexname
        """,
        (schema_name,),
    )

    has_hypopg = False
    engine_label = "pglite-pg17" if connection_url is None else "external-postgres"
    if connection_url is not None:
        ext = run_q("SELECT 1 AS ok FROM pg_extension WHERE extname = 'hypopg'")
        has_hypopg = bool(ext)

    cols_by_table: dict[str, list[IntrospectedColumn]] = {}
    for r in cols_rows:
        tname = str(r["table_name"])
        cols_by_table.setdefault(tname, []).append(
            IntrospectedColumn(
                name=str(r["column_name"]),
                data_type=str(r["data_type"]),
                nullable=bool(r["is_nullable"]),
                is_primary_key=bool(r["is_primary_key"]),
            )
        )

    idx_by_table: dict[str, list[IntrospectedIndex]] = {}
    for r in idx_rows:
        tname = str(r["table_name"])
        idx_by_table.setdefault(tname, []).append(
            IntrospectedIndex(
                name=str(r["index_name"]),
                definition=str(r["index_def"]),
            )
        )

    tables: list[IntrospectedTable] = []
    for tr in tables_rows:
        tname = str(tr["table_name"])
        tables.append(
            IntrospectedTable(
                schema_name=schema_name,
                name=tname,
                row_estimate=int(tr["row_estimate"] or 0),
                columns=cols_by_table.get(tname, []),
                indexes=idx_by_table.get(tname, []),
            )
        )

    return SchemaCatalog(
        schema_name=schema_name,
        database_engine=engine_label,
        has_hypopg=has_hypopg,
        tables=tables,
        generated_ddl=_build_ddl_from_tables(tables),
    )


def catalog_to_table_metas(catalog: SchemaCatalog) -> list[TableMeta]:
    """Convert introspected catalog into TableMeta list for the AST Index Advisor."""
    return [
        TableMeta(
            name=t.name.lower(),
            columns=[
                ColumnMeta(
                    name=c.name.lower(),
                    data_type=c.data_type.upper(),
                    is_primary_key=c.is_primary_key,
                    nullable=c.nullable,
                )
                for c in t.columns
            ],
            create_sql="",
        )
        for t in catalog.tables
    ]
