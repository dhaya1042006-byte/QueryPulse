from dataclasses import dataclass, field
import re
from pydantic import BaseModel
from sqlglot import exp

from app.analyzer import PlanNode, PlanSummary, run_explain
from app.db import (
    admin_exec,
    admin_query,
    admin_vacuum_analyze,
    validate_schema_name,
)
from app.security import TableMeta


class IndexRecommendation(BaseModel):
    index_name: str
    table_name: str
    columns: list[str]
    include_columns: list[str] = []
    partial_predicate: str | None = None
    create_sql: str
    rationale: str


class QueryWarning(BaseModel):
    severity: str  # "warning" | "info"
    title: str
    detail: str
    suggestion: str


class ComparisonMetrics(BaseModel):
    before_execution_ms: float
    after_execution_ms: float
    speedup_factor: float
    before_buffers_total: int
    after_buffers_total: int
    index_size_bytes: int
    before_root_op: str
    after_root_op: str


@dataclass
class _TableAccessProfile:
    eq_cols: list[str] = field(default_factory=list)
    range_cols: list[str] = field(default_factory=list)
    sort_cols: list[tuple[str, str]] = field(default_factory=list)  # (col, "ASC"|"DESC")
    expr_keys: list[str] = field(default_factory=list)  # e.g. "LOWER(email)"
    is_null_cols: list[str] = field(default_factory=list)
    selected_cols: set[str] = field(default_factory=set)
    select_star: bool = False


def _sanitize_ident(text: str) -> str:
    return re.sub(r"[^a-z0-9_]", "", text.lower())[:24]


def _extract_alias_map(query_ast: exp.Select, tables_by_name: dict[str, TableMeta]) -> dict[str, str]:
    """Map table aliases (or table names themselves) to canonical table names."""
    alias_map: dict[str, str] = {}
    for tbl in query_ast.find_all(exp.Table):
        tname = tbl.name.lower()
        if tname in tables_by_name:
            alias_map[tname] = tname
            if tbl.alias:
                alias_map[tbl.alias.lower()] = tname
    return alias_map


def _resolve_column(
    col: exp.Column,
    alias_map: dict[str, str],
    tables_by_name: dict[str, TableMeta],
) -> tuple[str, str] | None:
    """Resolve a sqlglot Column expression to (table_name, column_name)."""
    col_name = col.name.lower()
    tbl_ref = col.table.lower() if col.table else ""

    if tbl_ref and tbl_ref in alias_map:
        tname = alias_map[tbl_ref]
        if any(c.name == col_name for c in tables_by_name[tname].columns):
            return tname, col_name
        return None

    referenced_tables = set(alias_map.values()) or set(tables_by_name.keys())
    matches = [
        tname
        for tname in referenced_tables
        if tname in tables_by_name and any(c.name == col_name for c in tables_by_name[tname].columns)
    ]
    if len(matches) == 1:
        return matches[0], col_name
    return None


def _collect_seq_scan_tables(node: PlanNode, out: set[str]) -> None:
    if node.node_type == "Seq Scan" and node.relation_name:
        out.add(node.relation_name.lower())
    for c in node.children:
        _collect_seq_scan_tables(c, out)


def _detect_warnings(
    query_ast: exp.Select,
    alias_map: dict[str, str],
    tables_by_name: dict[str, TableMeta],
    baseline_plan: PlanSummary,
) -> list[QueryWarning]:
    warnings: list[QueryWarning] = []
    seen_titles: set[str] = set()

    def add_warning(severity: str, title: str, detail: str, suggestion: str) -> None:
        if title not in seen_titles:
            seen_titles.add(title)
            warnings.append(
                QueryWarning(severity=severity, title=title, detail=detail, suggestion=suggestion)
            )

    where = query_ast.args.get("where")
    if where:
        for pred in where.find_all((exp.EQ, exp.GT, exp.GTE, exp.LT, exp.LTE)):
            for side in (pred.left, pred.right):
                if isinstance(side, exp.Func) and not isinstance(side, exp.Literal):
                    cols = list(side.find_all(exp.Column))
                    if cols:
                        resolved = _resolve_column(cols[0], alias_map, tables_by_name)
                        col_label = f"{resolved[0]}.{resolved[1]}" if resolved else cols[0].name
                        fn_sql = side.sql(dialect="postgres")
                        add_warning(
                            "warning",
                            f"Non-sargable expression on {col_label}",
                            f"Wrapping '{col_label}' inside `{fn_sql}` prevents PostgreSQL from using a plain B-tree index.",
                            "Use the Auto Query Rewrite when available or create a matching expression index.",
                        )

        for like in where.find_all((exp.Like, exp.ILike)):
            pattern = like.expression
            if isinstance(pattern, exp.Literal) and str(pattern.this).startswith("%"):
                col_expr = like.this
                col_label = col_expr.sql(dialect="postgres")
                add_warning(
                    "warning",
                    f"Leading-wildcard pattern on {col_label}",
                    f"`{like.sql(dialect='postgres')}` starts with `%`, so a standard B-tree index cannot seek into it.",
                    "Use prefix matching (`'term%'`), full-text search (`tsvector`), or a `pg_trgm` GIN index (`USING gin (col gin_trgm_ops)`).",
                )

    def check_mismatch(node: PlanNode) -> None:
        if node.is_cardinality_mismatch:
            add_warning(
                "info",
                f"Planner cardinality misestimate on {node.node_type}",
                f"Estimated {node.plan_rows:,} rows vs. actual {node.actual_rows:,} rows. Skewed or correlated columns can cause suboptimal join choices.",
                "Run `ANALYZE` or create extended statistics (`CREATE STATISTICS ... ON col1, col2 FROM table`).",
            )
        for ch in node.children:
            check_mismatch(ch)

    check_mismatch(baseline_plan.root)

    if any(isinstance(e, exp.Star) for e in query_ast.expressions):
        add_warning(
            "info",
            "SELECT * prevents Index-Only Scans",
            "Fetching every column forces PostgreSQL to visit the main table heap even when an index contains your filter columns.",
            "Select only the columns you need so covering indexes (`INCLUDE (...)`) can serve queries directly from the index.",
        )

    return warnings


def _extract_balanced_parens(text: str, open_idx: int) -> str | None:
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1 : i]
    return None


def _split_top_level_commas(expr_list: str) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    for ch in expr_list:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if cur:
        parts.append("".join(cur).strip())
    return parts


def _normalize_key_token(token: str) -> str:
    """Normalize an index key element like `created_at DESC` or `lower((email)::text)`."""
    t = re.sub(r"\s+(ASC|DESC|NULLS\s+FIRST|NULLS\s+LAST)\b", "", token, flags=re.IGNORECASE).strip()
    t = re.sub(r"::\w+", "", t)
    t = t.replace('"', "").lower()
    # Simplify Postgres-normalized `lower((email))` -> `lower(email)`
    t = re.sub(r"\(\(\s*([a-z0-9_]+)\s*\)\)", r"(\1)", t)
    return re.sub(r"\s+", "", t)


def _extract_existing_index_prefixes(existing_defs: list[str]) -> list[list[str]]:
    """Parse pg_indexes.indexdef strings handling nested expression parens."""
    prefixes: list[list[str]] = []
    for definition in existing_defs:
        m = re.search(r"USING\s+\w+\s*\(", definition, flags=re.IGNORECASE)
        if not m:
            continue
        inner = _extract_balanced_parens(definition, m.end() - 1)
        if not inner:
            continue
        keys = [_normalize_key_token(p) for p in _split_top_level_commas(inner) if p.strip()]
        if keys:
            prefixes.append(keys)
    return prefixes


def _is_covered_by_existing(candidate_cols: list[str], existing_prefixes: list[list[str]]) -> bool:
    cand_norm = [_normalize_key_token(c) for c in candidate_cols]
    for prefix in existing_prefixes:
        if len(prefix) >= len(cand_norm) and prefix[: len(cand_norm)] == cand_norm:
            return True
    return False


def _build_index_sql(
    idx_name: str,
    table_name: str,
    ordered_cols: list[str],
    include_cols: list[str],
    partial_pred: str | None,
) -> str:
    sql_parts = [f"CREATE INDEX {idx_name} ON {table_name} ({', '.join(ordered_cols)})"]
    if include_cols:
        sql_parts.append(f"INCLUDE ({', '.join(include_cols)})")
    if partial_pred:
        sql_parts.append(f"WHERE {partial_pred}")
    return " ".join(sql_parts) + ";"


def generate_recommendations(
    query_ast: exp.Select,
    tables: list[TableMeta],
    baseline_plan: PlanSummary,
    existing_indexes_by_table: dict[str, list[str]] | None = None,
    distinct_counts: dict[tuple[str, str], float] | None = None,
) -> tuple[list[IndexRecommendation], list[QueryWarning]]:
    """Analyze query AST + pg_stats cardinality + baseline plan to produce ESR indexes."""
    tables_by_name = {t.name: t for t in tables}
    alias_map = _extract_alias_map(query_ast, tables_by_name)
    profiles: dict[str, _TableAccessProfile] = {t: _TableAccessProfile() for t in set(alias_map.values())}

    for expr in query_ast.expressions:
        if isinstance(expr, exp.Star):
            for p in profiles.values():
                p.select_star = True
        else:
            for col in expr.find_all(exp.Column):
                resolved = _resolve_column(col, alias_map, tables_by_name)
                if resolved:
                    profiles[resolved[0]].selected_cols.add(resolved[1])

    where = query_ast.args.get("where")
    if where:
        for eq in where.find_all(exp.EQ):
            if isinstance(eq.left, exp.Column) and isinstance(eq.right, exp.Literal):
                res = _resolve_column(eq.left, alias_map, tables_by_name)
                if res and res[1] not in profiles[res[0]].eq_cols:
                    profiles[res[0]].eq_cols.append(res[1])
            elif isinstance(eq.right, exp.Column) and isinstance(eq.left, exp.Literal):
                res = _resolve_column(eq.right, alias_map, tables_by_name)
                if res and res[1] not in profiles[res[0]].eq_cols:
                    profiles[res[0]].eq_cols.append(res[1])
            elif isinstance(eq.left, exp.Column) and isinstance(eq.right, exp.Column):
                for side in (eq.left, eq.right):
                    res = _resolve_column(side, alias_map, tables_by_name)
                    if res:
                        col_meta = next(
                            (c for c in tables_by_name[res[0]].columns if c.name == res[1]), None
                        )
                        if col_meta and not col_meta.is_primary_key and res[1] not in profiles[res[0]].eq_cols:
                            profiles[res[0]].eq_cols.append(res[1])
            else:
                # Expression index opportunity: LOWER(col) = 'val' or UPPER(col) = 'VAL'
                for fn_side, lit_side in ((eq.left, eq.right), (eq.right, eq.left)):
                    if isinstance(fn_side, (exp.Lower, exp.Upper)) and isinstance(lit_side, exp.Literal):
                        if isinstance(fn_side.this, exp.Column):
                            res = _resolve_column(fn_side.this, alias_map, tables_by_name)
                            if res:
                                fn_name = "LOWER" if isinstance(fn_side, exp.Lower) else "UPPER"
                                expr_key = f"{fn_name}({res[1]})"
                                if expr_key not in profiles[res[0]].expr_keys:
                                    profiles[res[0]].expr_keys.append(expr_key)

        for in_node in where.find_all(exp.In):
            if isinstance(in_node.this, exp.Column) and 1 <= len(in_node.expressions) <= 10:
                res = _resolve_column(in_node.this, alias_map, tables_by_name)
                if res and res[1] not in profiles[res[0]].eq_cols:
                    profiles[res[0]].eq_cols.append(res[1])

        for rng_node in where.find_all((exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between)):
            cols = list(rng_node.find_all(exp.Column))
            if isinstance(rng_node, exp.Between) and isinstance(rng_node.this, exp.Column):
                res = _resolve_column(rng_node.this, alias_map, tables_by_name)
                if res and res[1] not in profiles[res[0]].range_cols:
                    profiles[res[0]].range_cols.append(res[1])
            elif len(cols) == 1 and (isinstance(rng_node.left, exp.Column) or isinstance(rng_node.right, exp.Column)):
                col_expr = rng_node.left if isinstance(rng_node.left, exp.Column) else rng_node.right
                res = _resolve_column(col_expr, alias_map, tables_by_name)
                if res and res[1] not in profiles[res[0]].range_cols:
                    profiles[res[0]].range_cols.append(res[1])

        for is_node in where.find_all(exp.Is):
            if isinstance(is_node.this, exp.Column) and isinstance(is_node.expression, exp.Null):
                res = _resolve_column(is_node.this, alias_map, tables_by_name)
                if res and res[1] not in profiles[res[0]].is_null_cols:
                    profiles[res[0]].is_null_cols.append(res[1])

    for join in query_ast.args.get("joins") or []:
        on_expr = join.args.get("on")
        if on_expr:
            for eq in on_expr.find_all(exp.EQ):
                if isinstance(eq.left, exp.Column) and isinstance(eq.right, exp.Column):
                    for side in (eq.left, eq.right):
                        res = _resolve_column(side, alias_map, tables_by_name)
                        if res:
                            col_meta = next(
                                (c for c in tables_by_name[res[0]].columns if c.name == res[1]), None
                            )
                            if col_meta and not col_meta.is_primary_key and res[1] not in profiles[res[0]].eq_cols:
                                profiles[res[0]].eq_cols.append(res[1])

    order = query_ast.args.get("order")
    if order:
        for ordered in order.expressions:
            if isinstance(ordered.this, exp.Column):
                res = _resolve_column(ordered.this, alias_map, tables_by_name)
                if res:
                    direction = "DESC" if ordered.args.get("desc") else "ASC"
                    if not any(c == res[1] for c, _ in profiles[res[0]].sort_cols):
                        profiles[res[0]].sort_cols.append((res[1], direction))
    else:
        group = query_ast.args.get("group")
        if group:
            for g_expr in group.expressions:
                if isinstance(g_expr, exp.Column):
                    res = _resolve_column(g_expr, alias_map, tables_by_name)
                    if res and not any(c == res[1] for c, _ in profiles[res[0]].sort_cols):
                        profiles[res[0]].sort_cols.append((res[1], "ASC"))

    recommendations: list[IndexRecommendation] = []

    for table_name, prof in profiles.items():
        pk_cols = {c.name for c in tables_by_name[table_name].columns if c.is_primary_key}
        if not prof.eq_cols and not prof.range_cols and not prof.sort_cols and not prof.expr_keys:
            continue
        if (
            set(prof.eq_cols) <= pk_cols
            and not prof.range_cols
            and not prof.sort_cols
            and not prof.expr_keys
        ):
            continue

        # Sort equality columns by highest selectivity (distinct count descending) from pg_stats
        sorted_eq = list(prof.eq_cols)
        if distinct_counts:
            sorted_eq.sort(
                key=lambda c: distinct_counts.get((table_name, c), 10.0),
                reverse=True,
            )

        ordered_cols: list[str] = []
        ordered_col_names: set[str] = set()

        for c in sorted_eq:
            if c not in ordered_col_names:
                ordered_cols.append(c)
                ordered_col_names.add(c)

        for expr_k in prof.expr_keys:
            ordered_cols.append(expr_k)

        for c, direction in prof.sort_cols:
            if c not in ordered_col_names:
                ordered_cols.append(f"{c} DESC" if direction == "DESC" else c)
                ordered_col_names.add(c)

        for c in prof.range_cols:
            if c not in ordered_col_names:
                ordered_cols.append(c)
                ordered_col_names.add(c)

        if not ordered_cols:
            continue

        if existing_indexes_by_table:
            existing_defs = existing_indexes_by_table.get(table_name, [])
            if _is_covered_by_existing(ordered_cols, _extract_existing_index_prefixes(existing_defs)):
                continue

        include_cols: list[str] = []
        if not prof.select_star and prof.selected_cols:
            extra = sorted(c for c in prof.selected_cols if c not in ordered_col_names)
            if 0 < len(extra) <= 3:
                include_cols = extra

        partial_pred = None
        if prof.is_null_cols:
            partial_pred = " AND ".join(f"{c} IS NULL" for c in prof.is_null_cols[:2])

        idx_suffix = "_".join(_sanitize_ident(c.split()[0]) for c in ordered_cols[:3])
        idx_name = f"idx_{_sanitize_ident(table_name)}_{idx_suffix}"[:60]
        create_sql = _build_index_sql(idx_name, table_name, ordered_cols, include_cols, partial_pred)

        rationale_bits: list[str] = []
        if sorted_eq:
            if distinct_counts and len(sorted_eq) > 1:
                rationale_bits.append(
                    f"Orders equality filters ({', '.join(sorted_eq)}) by highest cardinality (`pg_stats`) to narrow the B-tree slice first."
                )
            else:
                rationale_bits.append(
                    f"Places equality filter(s) ({', '.join(sorted_eq)}) first to narrow the B-tree slice immediately."
                )
        if prof.expr_keys:
            rationale_bits.append(
                f"Indexes expression ({', '.join(prof.expr_keys)}) so case-insensitive lookups use the B-tree directly."
            )
        if prof.sort_cols:
            sort_desc = ", ".join(f"{c} {d}" for c, d in prof.sort_cols)
            rationale_bits.append(
                f"Includes ORDER BY / GROUP BY ({sort_desc}) so Postgres streams sorted rows without an in-memory Sort."
            )
        if prof.range_cols:
            rationale_bits.append(
                f"Includes range column(s) ({', '.join(prof.range_cols)}) for range seeks."
            )
        if include_cols:
            rationale_bits.append(
                f"Uses INCLUDE ({', '.join(include_cols)}) to enable an Index-Only Scan without heap fetches."
            )
        if partial_pred:
            rationale_bits.append(
                f"Adds `WHERE {partial_pred}` to shrink index size by excluding inactive rows."
            )

        recommendations.append(
            IndexRecommendation(
                index_name=idx_name,
                table_name=table_name,
                columns=ordered_cols,
                include_columns=include_cols,
                partial_predicate=partial_pred,
                create_sql=create_sql,
                rationale=" ".join(rationale_bits),
            )
        )

    warnings = _detect_warnings(query_ast, alias_map, tables_by_name, baseline_plan)
    return recommendations, warnings


def _build_ers_variant(rec: IndexRecommendation) -> IndexRecommendation | None:
    """When an index has separate sort + range columns, generate an Equality->Range->Sort variant."""
    # Look for a column with ASC/DESC or a trailing range column we can swap
    if len(rec.columns) < 3:
        return None
    # Simple swap of last two non-expression columns to test ESR vs ERS empirically
    cols = list(rec.columns)
    cols[-2], cols[-1] = cols[-1], cols[-2]
    alt_name = f"{rec.index_name[:52]}_alt"
    alt_sql = _build_index_sql(
        alt_name, rec.table_name, cols, rec.include_columns, rec.partial_predicate
    )
    return IndexRecommendation(
        index_name=alt_name,
        table_name=rec.table_name,
        columns=cols,
        include_columns=rec.include_columns,
        partial_predicate=rec.partial_predicate,
        create_sql=alt_sql,
        rationale=rec.rationale + " (Selected as empirically faster column order after benchmarking ESR vs. ERS.)",
    )


def verify_recommendations(
    schema_name: str,
    query_sql: str,
    recommendations: list[IndexRecommendation],
    baseline_plan: PlanSummary,
) -> tuple[PlanSummary | None, ComparisonMetrics | None, list[IndexRecommendation]]:
    """Benchmark candidate indexes (including ERS alternative when applicable) and pick fastest."""
    if not recommendations:
        return None, None, recommendations

    best_recs = list(recommendations)
    best_specs = [
        (rec.index_name, rec.table_name, rec.create_sql.rstrip(";") + ";")
        for rec in best_recs
    ]
    best_after, best_comp = verify_index_specs(schema_name, query_sql, best_specs, baseline_plan, runs=3)

    # If a single table recommendation has >= 3 columns (likely eq + sort + range), test ERS swap too
    if len(recommendations) == 1 and best_after is not None:
        alt = _build_ers_variant(recommendations[0])
        if alt is not None:
            alt_after, alt_comp = verify_index_specs(
                schema_name,
                query_sql,
                [(alt.index_name, alt.table_name, alt.create_sql)],
                baseline_plan,
                runs=3,
            )
            if alt_after and alt_comp and alt_after.execution_time_ms < best_after.execution_time_ms * 0.9:
                alt_final = alt.model_copy(
                    update={
                        "index_name": recommendations[0].index_name,
                        "create_sql": alt.create_sql.replace(alt.index_name, recommendations[0].index_name),
                    }
                )
                return alt_after, alt_comp, [alt_final]

    return best_after, best_comp, best_recs


def verify_index_specs(
    schema_name: str,
    query_sql: str,
    index_specs: list[tuple[str, str, str]],
    baseline_plan: PlanSummary,
    runs: int = 3,
) -> tuple[PlanSummary | None, ComparisonMetrics | None]:
    """Benchmark arbitrary (index_name, table_name, create_sql) specs in sandbox."""
    if not index_specs:
        return None, None

    validate_schema_name(schema_name)
    created_indexes: list[str] = []
    total_index_bytes = 0

    try:
        statements = [f"SET search_path TO {schema_name};"]
        for idx_name, _tbl, create_sql in index_specs:
            statements.append(create_sql.rstrip(";") + ";")
            created_indexes.append(idx_name)
        statements.append("SET search_path TO public;")
        admin_exec("\n".join(statements))

        for table_name in {tbl for _idx, tbl, _sql in index_specs}:
            admin_vacuum_analyze(schema_name, table_name)

        for idx_name in created_indexes:
            rows = admin_query(f"SELECT pg_relation_size('{schema_name}.{idx_name}') AS sz")
            if rows:
                total_index_bytes += int(rows[0].get("sz") or 0)

        after_plan = run_explain(schema_name, query_sql, runs=runs)

        before_ms = baseline_plan.execution_time_ms
        after_ms = after_plan.execution_time_ms
        speedup = round(before_ms / max(after_ms, 0.01), 1)

        before_buf = baseline_plan.total_buffers_hit + baseline_plan.total_buffers_read
        after_buf = after_plan.total_buffers_hit + after_plan.total_buffers_read

        comparison = ComparisonMetrics(
            before_execution_ms=before_ms,
            after_execution_ms=after_ms,
            speedup_factor=speedup,
            before_buffers_total=before_buf,
            after_buffers_total=after_buf,
            index_size_bytes=total_index_bytes,
            before_root_op=baseline_plan.root.node_type,
            after_root_op=after_plan.root.node_type,
        )
        return after_plan, comparison
    finally:
        if created_indexes:
            drop_sql = "\n".join(
                f"DROP INDEX IF EXISTS {schema_name}.{idx_name};" for idx_name in created_indexes
            )
            admin_exec(drop_sql)
