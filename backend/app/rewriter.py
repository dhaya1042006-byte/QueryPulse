from datetime import date, timedelta
from pydantic import BaseModel
import sqlglot
from sqlglot import exp


class RewriteChange(BaseModel):
    rule_name: str
    original_sql: str
    rewritten_sql: str
    reason: str


class QueryRewriteResult(BaseModel):
    rewritten_query: str
    changes: list[RewriteChange]
    rewritten_only_ms: float | None = None
    rewritten_with_index_ms: float | None = None


def _build_date_range(col: exp.Column, start_iso: str, end_iso: str, wrap_paren: bool) -> exp.Expression:
    gte_expr = exp.GTE(this=col.copy(), expression=exp.Literal.string(start_iso))
    lt_expr = exp.LT(this=col.copy(), expression=exp.Literal.string(end_iso))
    and_expr = exp.And(this=gte_expr, expression=lt_expr)
    return exp.Paren(this=and_expr) if wrap_paren else and_expr


def _needs_paren(node: exp.Expression) -> bool:
    return isinstance(node.parent, (exp.Or, exp.Not))


def _next_month_start(d: date) -> date:
    if d.month == 12:
        return date(d.year + 1, 1, 1)
    return date(d.year, d.month + 1, 1)


def _rewrite_eq_node(eq_node: exp.EQ, changes: list[RewriteChange]) -> exp.Expression | None:
    """Attempt a semantically equivalent sargable rewrite on an EQ predicate."""
    left, right = eq_node.left, eq_node.right
    # Normalize so candidate function/cast is on fn_side and literal is on lit_side
    if isinstance(right, (exp.Extract, exp.TimestampTrunc, exp.Cast, exp.Left, exp.Coalesce)) and isinstance(
        left, exp.Literal
    ):
        fn_side, lit_side = right, left
    elif isinstance(left, (exp.Extract, exp.TimestampTrunc, exp.Cast, exp.Left, exp.Coalesce)) and isinstance(
        right, exp.Literal
    ):
        fn_side, lit_side = left, right
    else:
        return None

    orig_sql = eq_node.sql(dialect="postgres")
    wrap_paren = _needs_paren(eq_node)

    # 1. EXTRACT(YEAR FROM col) = 2026 -> col >= '2026-01-01' AND col < '2027-01-01'
    if isinstance(fn_side, exp.Extract):
        unit = (fn_side.this.name if fn_side.this else "").upper()
        col = fn_side.expression
        if unit == "YEAR" and isinstance(col, exp.Column) and not lit_side.is_string:
            try:
                year = int(str(lit_side.this))
                rewritten = _build_date_range(col, f"{year:04d}-01-01", f"{year + 1:04d}-01-01", wrap_paren)
                changes.append(
                    RewriteChange(
                        rule_name="Sargable Year Range",
                        original_sql=orig_sql,
                        rewritten_sql=rewritten.sql(dialect="postgres"),
                        reason="Replaces EXTRACT(YEAR FROM ...) with a direct half-open date range so B-tree indexes on the timestamp column can be used.",
                    )
                )
                return rewritten
            except ValueError:
                return None

    # 2. DATE_TRUNC('day'|'month'|'year', col) = '2026-06-01'
    if isinstance(fn_side, exp.TimestampTrunc) and isinstance(fn_side.this, exp.Column) and lit_side.is_string:
        unit_node = fn_side.args.get("unit")
        unit = (unit_node.name if unit_node else "").upper()
        col = fn_side.this
        raw_date = str(lit_side.this).split("T")[0].split(" ")[0]
        try:
            start_d = date.fromisoformat(raw_date)
        except ValueError:
            return None

        if unit == "DAY":
            end_d = start_d + timedelta(days=1)
        elif unit == "MONTH":
            start_d = date(start_d.year, start_d.month, 1)
            end_d = _next_month_start(start_d)
        elif unit == "YEAR":
            start_d = date(start_d.year, 1, 1)
            end_d = date(start_d.year + 1, 1, 1)
        else:
            return None

        rewritten = _build_date_range(col, start_d.isoformat(), end_d.isoformat(), wrap_paren)
        changes.append(
            RewriteChange(
                rule_name=f"Sargable DATE_TRUNC({unit.lower()})",
                original_sql=orig_sql,
                rewritten_sql=rewritten.sql(dialect="postgres"),
                reason="Replaces DATE_TRUNC() with an explicit >= / < range predicate so PostgreSQL can seek into an index.",
            )
        )
        return rewritten

    # 3. CAST(col AS DATE) = '2026-06-01' or col::date = '2026-06-01'
    if isinstance(fn_side, exp.Cast) and isinstance(fn_side.this, exp.Column) and lit_side.is_string:
        to_type = fn_side.to
        if to_type and to_type.this == exp.DataType.Type.DATE:
            try:
                start_d = date.fromisoformat(str(lit_side.this).strip())
                end_d = start_d + timedelta(days=1)
            except ValueError:
                return None
            rewritten = _build_date_range(fn_side.this, start_d.isoformat(), end_d.isoformat(), wrap_paren)
            changes.append(
                RewriteChange(
                    rule_name="Sargable Date Cast",
                    original_sql=orig_sql,
                    rewritten_sql=rewritten.sql(dialect="postgres"),
                    reason="Eliminates ::date / CAST(... AS DATE) wrapper around the column so a timestamp index remains usable.",
                )
            )
            return rewritten

    # 4. LEFT(col, N) = 'abc' -> col LIKE 'abc%' (when len == N and no LIKE wildcards)
    if isinstance(fn_side, exp.Left) and isinstance(fn_side.this, exp.Column) and lit_side.is_string:
        n_expr = fn_side.expression
        prefix = str(lit_side.this)
        if isinstance(n_expr, exp.Literal) and not n_expr.is_string:
            try:
                n_val = int(str(n_expr.this))
            except ValueError:
                n_val = -1
            if n_val == len(prefix) and "%" not in prefix and "_" not in prefix:
                rewritten = exp.Like(
                    this=fn_side.this.copy(),
                    expression=exp.Literal.string(f"{prefix}%"),
                )
                changes.append(
                    RewriteChange(
                        rule_name="Prefix LIKE Rewrite",
                        original_sql=orig_sql,
                        rewritten_sql=rewritten.sql(dialect="postgres"),
                        reason="Replaces LEFT(col, N) with a prefix LIKE pattern so pattern/B-tree indexes can seek by prefix.",
                    )
                )
                return rewritten

    # 5. COALESCE(col, 'fallback') = 'target' (where fallback != target) -> col = 'target'
    if isinstance(fn_side, exp.Coalesce) and isinstance(fn_side.this, exp.Column):
        fallbacks = fn_side.expressions
        if len(fallbacks) == 1 and isinstance(fallbacks[0], exp.Literal):
            fb_val = str(fallbacks[0].this)
            target_val = str(lit_side.this)
            if fb_val != target_val:
                rewritten = exp.EQ(this=fn_side.this.copy(), expression=lit_side.copy())
                changes.append(
                    RewriteChange(
                        rule_name="Unwrap COALESCE Filter",
                        original_sql=orig_sql,
                        rewritten_sql=rewritten.sql(dialect="postgres"),
                        reason="Removes redundant COALESCE() wrapper when the target value differs from the null fallback, enabling direct index equality lookup.",
                    )
                )
                return rewritten

    return None


def rewrite_query_ast(query_ast: exp.Select) -> QueryRewriteResult | None:
    """Apply semantically equivalent sargable rewrites to a SELECT AST."""
    changes: list[RewriteChange] = []
    cloned = query_ast.copy()

    def _transform(node: exp.Expression) -> exp.Expression:
        if isinstance(node, exp.EQ):
            # Only transform inside WHERE clauses
            if node.find_ancestor(exp.Where) is not None:
                replaced = _rewrite_eq_node(node, changes)
                if replaced is not None:
                    return replaced
        return node

    transformed = cloned.transform(_transform)
    if not changes:
        return None

    formatted_sql = transformed.sql(dialect="postgres", pretty=True) + ";"
    return QueryRewriteResult(
        rewritten_query=formatted_sql,
        changes=changes,
    )
