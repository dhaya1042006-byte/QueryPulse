import unittest

from app.advisor import generate_recommendations
from app.analyzer import normalize_raw_plan
from app.security import parse_and_validate_ddl, parse_and_validate_query


def _dummy_plan():
    return normalize_raw_plan(
        {
            "Execution Time": 25.0,
            "Planning Time": 0.2,
            "Plan": {
                "Node Type": "Seq Scan",
                "Relation Name": "orders",
                "Actual Total Time": 25.0,
                "Actual Loops": 1,
                "Plan Rows": 500,
                "Actual Rows": 500,
                "Rows Removed by Filter": 50000,
                "Shared Hit Blocks": 1000,
                "Shared Read Blocks": 0,
            },
        }
    )


class TestIndexAdvisor(unittest.TestCase):
    def test_selectivity_orders_high_cardinality_equality_first(self):
        tables = parse_and_validate_ddl(
            """
            CREATE TABLE orders (
                id BIGSERIAL PRIMARY KEY,
                status VARCHAR(20) NOT NULL,
                tenant_id INT NOT NULL,
                total_amount NUMERIC(10, 2) NOT NULL
            );
            """
        )
        # status appears before tenant_id in SQL, but tenant_id has far higher n_distinct
        ast = parse_and_validate_query(
            "SELECT id, total_amount FROM orders WHERE status = 'paid' AND tenant_id = 42 ORDER BY total_amount DESC;"
        )
        recs, _ = generate_recommendations(
            query_ast=ast,
            tables=tables,
            baseline_plan=_dummy_plan(),
            distinct_counts={("orders", "status"): 5.0, ("orders", "tenant_id"): 500.0},
        )
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].columns[:3], ["tenant_id", "status", "total_amount DESC"])
        self.assertEqual(recs[0].include_columns, ["id"])

    def test_skips_existing_covered_index_with_nested_parens(self):
        tables = parse_and_validate_ddl(
            "CREATE TABLE users (id BIGSERIAL PRIMARY KEY, email VARCHAR(120) NOT NULL);"
        )
        ast = parse_and_validate_query(
            "SELECT id FROM users WHERE LOWER(email) = 'a@b.com';"
        )
        recs, _ = generate_recommendations(
            query_ast=ast,
            tables=tables,
            baseline_plan=_dummy_plan(),
            existing_indexes_by_table={
                "users": ["CREATE INDEX idx_u_lower_email ON public.users USING btree (lower((email)::text))"]
            },
        )
        self.assertEqual(len(recs), 0)

    def test_recommends_expression_index_when_missing(self):
        tables = parse_and_validate_ddl(
            "CREATE TABLE users (id BIGSERIAL PRIMARY KEY, email VARCHAR(120) NOT NULL);"
        )
        ast = parse_and_validate_query(
            "SELECT id FROM users WHERE LOWER(email) = 'a@b.com';"
        )
        recs, _ = generate_recommendations(
            query_ast=ast,
            tables=tables,
            baseline_plan=_dummy_plan(),
        )
        self.assertEqual(len(recs), 1)
        self.assertIn("LOWER(email)", recs[0].create_sql)


if __name__ == "__main__":
    unittest.main()
