import unittest
import sqlglot

from app.rewriter import rewrite_query_ast


class TestQueryRewriter(unittest.TestCase):
    def test_extract_year_rewrite(self):
        ast = sqlglot.parse_one(
            "SELECT id FROM orders WHERE EXTRACT(YEAR FROM created_at) = 2026;",
            read="postgres",
        )
        rw = rewrite_query_ast(ast)
        self.assertIsNotNone(rw)
        assert rw is not None
        self.assertIn("created_at >= '2026-01-01'", rw.rewritten_query)
        self.assertIn("created_at < '2027-01-01'", rw.rewritten_query)

    def test_or_precedence_wrapped_in_parens(self):
        ast = sqlglot.parse_one(
            "SELECT id FROM orders WHERE status = 'vip' OR EXTRACT(YEAR FROM created_at) = 2026;",
            read="postgres",
        )
        rw = rewrite_query_ast(ast)
        assert rw is not None
        normalized = " ".join(rw.rewritten_query.split())
        self.assertIn("( created_at >= '2026-01-01' AND created_at < '2027-01-01' )", normalized)

    def test_date_trunc_and_cast_and_left_and_coalesce(self):
        cases = [
            ("SELECT id FROM t WHERE DATE_TRUNC('month', created_at) = '2026-06-01'", "created_at < '2026-07-01'"),
            ("SELECT id FROM t WHERE created_at::date = '2026-06-01'", "created_at < '2026-06-02'"),
            ("SELECT id FROM t WHERE LEFT(code, 3) = 'INV'", "code LIKE 'INV%'"),
            ("SELECT id FROM t WHERE COALESCE(status, 'none') = 'paid'", "status = 'paid'"),
        ]
        for sql, expected in cases:
            rw = rewrite_query_ast(sqlglot.parse_one(sql, read="postgres"))
            self.assertIsNotNone(rw, f"Expected rewrite for: {sql}")
            assert rw is not None
            self.assertIn(expected, rw.rewritten_query)

    def test_noop_on_clean_query(self):
        ast = sqlglot.parse_one(
            "SELECT id FROM orders WHERE status = 'paid' AND created_at >= '2026-01-01';",
            read="postgres",
        )
        self.assertIsNone(rewrite_query_ast(ast))


if __name__ == "__main__":
    unittest.main()
