from datetime import date, datetime, timedelta, timezone
import random
import re
import uuid

from sqlglot import exp

from app.db import admin_exec, admin_vacuum_analyze, copy_tsv_rows
from app.security import ColumnMeta, TableMeta


def _extract_query_literals(query_ast: exp.Select) -> dict[str, list[str]]:
    """Collect literal hints referenced in WHERE clauses per column name.

    Inspects =, IN (...), LIKE prefixes, and LOWER/UPPER wrappers so synthetic
    rows achieve realistic selectivity instead of matching zero rows.
    """
    literals: dict[str, list[str]] = {}
    where = query_ast.args.get("where")
    if not where:
        return literals

    def _add(col_name: str, val: str) -> None:
        literals.setdefault(col_name.lower(), []).append(val)

    for node in where.find_all((exp.EQ, exp.In, exp.Like, exp.ILike)):
        if isinstance(node, exp.EQ):
            col = node.left if isinstance(node.left, exp.Column) else (
                node.right if isinstance(node.right, exp.Column) else None
            )
            lit = node.right if isinstance(node.right, exp.Literal) else (
                node.left if isinstance(node.left, exp.Literal) else None
            )
            if col and lit:
                _add(col.name, str(lit.this))
            # Handle LOWER(col) = 'val' or LEFT(col, N) = 'PRE'
            for fn_side, lit_side in ((node.left, node.right), (node.right, node.left)):
                if isinstance(fn_side, (exp.Lower, exp.Upper)) and isinstance(lit_side, exp.Literal):
                    if isinstance(fn_side.this, exp.Column):
                        _add(fn_side.this.name, str(lit_side.this))
                elif isinstance(fn_side, exp.Left) and isinstance(lit_side, exp.Literal):
                    if isinstance(fn_side.this, exp.Column):
                        _add(fn_side.this.name, f"{lit_side.this}_sample")
        elif isinstance(node, exp.In) and isinstance(node.this, exp.Column):
            for item in node.expressions:
                if isinstance(item, exp.Literal):
                    _add(node.this.name, str(item.this))
        elif isinstance(node, (exp.Like, exp.ILike)) and isinstance(node.this, exp.Column):
            if isinstance(node.expression, exp.Literal):
                pat = str(node.expression.this).replace("%", "").replace("_", "")
                if pat:
                    _add(node.this.name, f"{pat}_item")
    return literals


def _topo_sort_tables(tables: list[TableMeta]) -> list[TableMeta]:
    """Order tables so referenced parent tables are seeded before child tables."""
    by_name = {t.name: t for t in tables}
    visited: set[str] = set()
    ordered: list[TableMeta] = []

    def visit(table: TableMeta) -> None:
        if table.name in visited:
            return
        visited.add(table.name)
        for col in table.columns:
            if col.references_table and col.references_table in by_name:
                visit(by_name[col.references_table])
        ordered.append(table)

    for t in tables:
        visit(t)
    return ordered


def _is_serial_type(dtype: str) -> bool:
    return any(tok in dtype for tok in ("SERIAL", "BIGSERIAL", "SMALLSERIAL"))


def _generate_value(
    col: ColumnMeta,
    row_idx: int,
    total_rows: int,
    rng: random.Random,
    hinted_literals: list[str] | None,
    parent_key_count: int | None,
    base_time: datetime,
) -> object:
    dtype = col.data_type.upper()

    if col.nullable and not col.is_primary_key and not col.references_table and rng.random() < 0.05:
        if col.name in {"deleted_at", "archived_at"}:
            return None if rng.random() < 0.92 else base_time - timedelta(days=rng.randint(1, 90))
        return None

    if col.references_table and parent_key_count:
        return rng.randint(1, parent_key_count)

    if col.is_primary_key and ("INT" in dtype or _is_serial_type(dtype)):
        return row_idx + 1

    if hinted_literals and rng.random() < 0.12:
        raw = rng.choice(hinted_literals)
        if "INT" in dtype:
            try:
                return int(raw)
            except ValueError:
                pass
        elif any(t in dtype for t in ("NUMERIC", "DECIMAL", "FLOAT", "DOUBLE", "REAL")):
            try:
                return float(raw)
            except ValueError:
                pass
        elif "BOOL" in dtype:
            return raw.lower() in ("true", "1", "t")
        else:
            return raw

    if "UUID" in dtype:
        return str(uuid.UUID(int=rng.getrandbits(128)))

    if "BOOL" in dtype:
        return rng.random() < 0.5

    if any(t in dtype for t in ("TIMESTAMP", "TIMESTAMPTZ")):
        return base_time - timedelta(seconds=rng.randint(0, 60 * 60 * 24 * 730))

    if dtype == "DATE":
        return (base_time - timedelta(days=rng.randint(0, 730))).date()

    if "INT" in dtype or _is_serial_type(dtype):
        if "tenant" in col.name or "org" in col.name or "account" in col.name:
            return rng.randint(1, max(50, min(500, total_rows // 100)))
        if "user" in col.name or "customer" in col.name:
            return rng.randint(1, max(100, total_rows // 10))
        return rng.randint(1, 10_000)

    if any(t in dtype for t in ("NUMERIC", "DECIMAL", "FLOAT", "DOUBLE", "REAL")):
        return round(rng.uniform(5.0, 2500.0), 2)

    name = col.name
    if "status" in name:
        return rng.choices(
            ["pending", "paid", "shipped", "cancelled", "refunded"],
            weights=[0.15, 0.45, 0.25, 0.10, 0.05],
        )[0]
    if "country" in name:
        return rng.choice(["US", "IN", "GB", "DE", "CA", "FR", "JP", "AU"])
    if "plan" in name or "tier" in name:
        return rng.choice(["free", "starter", "pro", "enterprise"])
    if "email" in name:
        return f"user_{row_idx}_{rng.randint(100, 999)}@example.com"
    if "event" in name or "type" in name:
        return rng.choice(["page_view", "signup", "checkout", "upgrade", "error"])
    if "json" in dtype:
        return '{"source": "web", "version": 1}'

    text_val = f"{name}_{rng.randint(1, max(50, total_rows // 20))}"
    varchar_match = re.search(r"(?:VARCHAR|CHAR)\s*\(\s*(\d+)\s*\)", dtype)
    if varchar_match:
        max_len = max(1, int(varchar_match.group(1)))
        return text_val[:max_len]
    return text_val


def _format_tsv_cell(val: object) -> str:
    if val is None:
        return r"\N"
    if isinstance(val, bool):
        return "t" if val else "f"
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    s = str(val)
    return (
        s.replace("\\", "\\\\")
        .replace("\t", "\\t")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )


def seed_sandbox_schema(
    schema_name: str,
    tables: list[TableMeta],
    query_ast: exp.Select,
    row_count: int,
) -> dict[str, int]:
    """Create tables in schema_name and bulk-load synthetic rows via Postgres COPY."""
    ordered_tables = _topo_sort_tables(tables)
    literals = _extract_query_literals(query_ast)
    rng = random.Random(42)
    base_time = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)

    table_row_counts: dict[str, int] = {}
    ts_comment = datetime.now(timezone.utc).isoformat().replace("'", "''")

    ddl_batch = [
        f"CREATE SCHEMA {schema_name};",
        f"COMMENT ON SCHEMA {schema_name} IS '{ts_comment}';",
        f"SET search_path TO {schema_name};",
    ]
    for table in ordered_tables:
        ddl_batch.append(table.create_sql.rstrip(";") + ";")
    ddl_batch.append("SET search_path TO public;")
    admin_exec("\n".join(ddl_batch))

    referenced_parents = {
        col.references_table
        for t in ordered_tables
        for col in t.columns
        if col.references_table
    }

    for table in ordered_tables:
        target_rows = (
            max(5_000, row_count // 5)
            if table.name in referenced_parents and len(ordered_tables) > 1
            else row_count
        )
        col_names = [c.name for c in table.columns]

        lines: list[str] = []
        for idx in range(target_rows):
            row_cells = [
                _format_tsv_cell(
                    _generate_value(
                        col=col,
                        row_idx=idx,
                        total_rows=target_rows,
                        rng=rng,
                        hinted_literals=literals.get(col.name),
                        parent_key_count=table_row_counts.get(col.references_table or ""),
                        base_time=base_time,
                    )
                )
                for col in table.columns
            ]
            lines.append("\t".join(row_cells))

        copy_tsv_rows(schema_name, table.name, col_names, "\n".join(lines))
        admin_vacuum_analyze(schema_name, table.name)
        table_row_counts[table.name] = target_rows

    return table_row_counts
