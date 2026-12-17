from dataclasses import dataclass, field
import sqlglot
from sqlglot import exp

BLOCKED_FUNCTIONS = {
    "pg_sleep",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "pg_reload_conf",
    "pg_rotate_logfile",
    "dblink",
    "dblink_exec",
    "dblink_connect",
    "lo_import",
    "lo_export",
    "lo_get",
    "lo_put",
    "current_setting",
    "set_config",
    "inet_server_addr",
    "inet_client_addr",
    "query_to_xml",
}


class SqlValidationError(ValueError):
    """Raised when user-supplied DDL or SQL query fails AST safety checks."""


@dataclass
class ColumnMeta:
    name: str
    data_type: str
    is_primary_key: bool = False
    is_unique: bool = False
    nullable: bool = True
    references_table: str | None = None
    references_column: str | None = None


@dataclass
class TableMeta:
    name: str
    columns: list[ColumnMeta] = field(default_factory=list)
    create_sql: str = ""


def _check_blocked_functions(tree: exp.Expression) -> None:
    """Reject dangerous Postgres system/admin functions inside any AST."""
    for func in tree.find_all((exp.Anonymous, exp.Func)):
        if isinstance(func, exp.Anonymous):
            fn_name = func.name.lower()
        else:
            fn_name = func.sql_name().lower()
        if fn_name in BLOCKED_FUNCTIONS or fn_name.startswith("pg_"):
            # Allow harmless date/string/math helpers if any start with pg_, block all admin pg_*
            if fn_name not in {"pg_typeof"}:
                raise SqlValidationError(f"Function '{fn_name}' is not allowed in the sandbox.")


def parse_and_validate_ddl(ddl_sql: str) -> list[TableMeta]:
    """Parse DDL and allow only CREATE TABLE statements (max 8 tables)."""
    if not ddl_sql or not ddl_sql.strip():
        raise SqlValidationError("Schema DDL cannot be empty.")

    try:
        statements = sqlglot.parse(ddl_sql, read="postgres")
    except sqlglot.errors.ParseError as exc:
        raise SqlValidationError(f"Invalid DDL syntax: {exc}") from exc

    statements = [s for s in statements if s is not None]
    if not statements:
        raise SqlValidationError("No valid CREATE TABLE statements found.")
    if len(statements) > 8:
        raise SqlValidationError("Maximum of 8 tables allowed per sandbox schema.")

    tables: list[TableMeta] = []
    seen_names: set[str] = set()

    for stmt in statements:
        if not isinstance(stmt, exp.Create) or (stmt.args.get("kind") or "").upper() != "TABLE":
            raise SqlValidationError(
                "Only CREATE TABLE statements are allowed in the Schema DDL box."
            )
        _check_blocked_functions(stmt)

        schema_expr = stmt.this
        if isinstance(schema_expr, exp.Schema):
            table_ident = schema_expr.this
            col_defs = [e for e in schema_expr.expressions if isinstance(e, exp.ColumnDef)]
            constraints = [e for e in schema_expr.expressions if not isinstance(e, exp.ColumnDef)]
        elif isinstance(schema_expr, exp.Table):
            table_ident = schema_expr
            col_defs = []
            constraints = []
        else:
            raise SqlValidationError("Could not parse table definition.")

        table_name = table_ident.name.lower()
        if table_name in seen_names:
            raise SqlValidationError(f"Duplicate table name '{table_name}'.")
        seen_names.add(table_name)

        table_pk_cols: set[str] = set()
        table_fk_map: dict[str, tuple[str, str]] = {}
        for c in constraints:
            if isinstance(c, exp.PrimaryKey):
                for key_col in c.expressions:
                    table_pk_cols.add(key_col.name.lower())
            elif isinstance(c, exp.ForeignKey):
                fk_cols = [e.name.lower() for e in c.expressions]
                ref = c.args.get("reference")
                if ref and isinstance(ref, exp.Reference):
                    ref_schema = ref.this
                    if isinstance(ref_schema, exp.Schema):
                        ref_table = ref_schema.this.name.lower()
                        ref_cols = [e.name.lower() for e in ref_schema.expressions]
                        for lc, rc in zip(fk_cols, ref_cols):
                            table_fk_map[lc] = (ref_table, rc)

        columns: list[ColumnMeta] = []
        for col_def in col_defs:
            col_name = col_def.name.lower()
            kind = col_def.args.get("kind")
            data_type = kind.sql(dialect="postgres").upper() if kind else "TEXT"

            is_pk = col_name in table_pk_cols
            is_unique = False
            nullable = not is_pk
            ref_table: str | None = None
            ref_col: str | None = None

            if col_name in table_fk_map:
                ref_table, ref_col = table_fk_map[col_name]

            for cons in col_def.constraints:
                kind_cons = cons.kind
                if isinstance(kind_cons, exp.PrimaryKeyColumnConstraint):
                    is_pk = True
                    nullable = False
                elif isinstance(kind_cons, exp.UniqueColumnConstraint):
                    is_unique = True
                elif isinstance(kind_cons, exp.NotNullColumnConstraint):
                    nullable = False
                elif isinstance(kind_cons, exp.Reference):
                    ref_schema = kind_cons.this
                    if isinstance(ref_schema, exp.Schema):
                        ref_table = ref_schema.this.name.lower()
                        if ref_schema.expressions:
                            ref_col = ref_schema.expressions[0].name.lower()

            columns.append(
                ColumnMeta(
                    name=col_name,
                    data_type=data_type,
                    is_primary_key=is_pk,
                    is_unique=is_unique,
                    nullable=nullable,
                    references_table=ref_table,
                    references_column=ref_col,
                )
            )

        if not columns:
            raise SqlValidationError(f"Table '{table_name}' must define at least one column.")

        # Strip explicit schema qualifiers so tables live inside our isolated sandbox schema
        if isinstance(table_ident, exp.Table):
            table_ident.set("db", None)
            table_ident.set("catalog", None)

        tables.append(
            TableMeta(
                name=table_name,
                columns=columns,
                create_sql=stmt.sql(dialect="postgres"),
            )
        )

    return tables


def parse_and_validate_query(query_sql: str) -> exp.Select:
    """Parse query and allow only a single SELECT (or WITH ... SELECT) statement."""
    if not query_sql or not query_sql.strip():
        raise SqlValidationError("SQL query cannot be empty.")

    try:
        statements = sqlglot.parse(query_sql, read="postgres")
    except sqlglot.errors.ParseError as exc:
        raise SqlValidationError(f"Invalid SQL query syntax: {exc}") from exc

    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise SqlValidationError("Please provide exactly one SELECT statement.")

    stmt = statements[0]
    if not isinstance(stmt, exp.Select):
        raise SqlValidationError("Only read-only SELECT queries (including CTEs) are allowed.")

    if stmt.args.get("into"):
        raise SqlValidationError("SELECT INTO is not allowed.")

    _check_blocked_functions(stmt)
    return stmt


def parse_and_validate_create_indexes(index_sql: str) -> list[tuple[str, str, str]]:
    """Validate custom CREATE INDEX statements and return (index_name, table_name, sql)."""
    if not index_sql or not index_sql.strip():
        raise SqlValidationError("Please provide at least one CREATE INDEX statement.")

    try:
        statements = sqlglot.parse(index_sql, read="postgres")
    except sqlglot.errors.ParseError as exc:
        raise SqlValidationError(f"Invalid CREATE INDEX syntax: {exc}") from exc

    statements = [s for s in statements if s is not None]
    if not statements or len(statements) > 6:
        raise SqlValidationError("Provide between 1 and 6 CREATE INDEX statements.")

    specs: list[tuple[str, str, str]] = []
    for idx, stmt in enumerate(statements, start=1):
        if not isinstance(stmt, exp.Create) or (stmt.args.get("kind") or "").upper() != "INDEX":
            raise SqlValidationError("Only CREATE INDEX statements are allowed here.")
        _check_blocked_functions(stmt)

        idx_node = stmt.this
        if not isinstance(idx_node, exp.Index):
            raise SqlValidationError("Could not parse CREATE INDEX target.")
        table_expr = idx_node.args.get("table")
        if not isinstance(table_expr, exp.Table):
            raise SqlValidationError("CREATE INDEX must specify a valid table.")

        table_expr.set("db", None)
        table_expr.set("catalog", None)
        table_name = table_expr.name.lower()
        idx_name = (idx_node.name or f"idx_custom_{table_name}_{idx}").lower()
        if not idx_node.name:
            idx_node.set("this", exp.to_identifier(idx_name))

        specs.append((idx_name, table_name, stmt.sql(dialect="postgres").rstrip(";") + ";"))

    return specs
