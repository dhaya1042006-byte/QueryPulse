import unittest

from app.analyzer import normalize_raw_plan


class TestPlanNormalizer(unittest.TestCase):
    def test_exclusive_time_with_nested_loop_multipliers(self):
        raw = {
            "Execution Time": 12.0,
            "Planning Time": 0.4,
            "Plan": {
                "Node Type": "Nested Loop",
                "Actual Total Time": 12.0,
                "Actual Loops": 1,
                "Plan Rows": 100,
                "Actual Rows": 100,
                "Shared Hit Blocks": 10,
                "Shared Read Blocks": 0,
                "Plans": [
                    {
                        "Node Type": "Seq Scan",
                        "Relation Name": "users",
                        "Actual Total Time": 2.0,
                        "Actual Loops": 1,
                        "Plan Rows": 10,
                        "Actual Rows": 10,
                        "Rows Removed by Filter": 990,
                        "Shared Hit Blocks": 20,
                        "Shared Read Blocks": 5,
                    },
                    {
                        "Node Type": "Index Only Scan",
                        "Relation Name": "orders",
                        "Index Name": "idx_orders_uid",
                        "Actual Total Time": 0.5,
                        "Actual Loops": 10,  # 0.5 * 10 = 5.0 ms total
                        "Plan Rows": 10,
                        "Actual Rows": 10,
                        "Heap Fetches": 0,
                        "Shared Hit Blocks": 30,
                        "Shared Read Blocks": 0,
                    },
                ],
            },
        }
        summary = normalize_raw_plan(raw)
        # Nested Loop exclusive = 12.0 - (2.0*1 + 0.5*10) = 5.0 ms
        self.assertAlmostEqual(summary.root.exclusive_time_ms, 5.0, places=2)
        self.assertEqual(summary.total_buffers_hit, 60)
        self.assertEqual(summary.total_buffers_read, 5)
        self.assertEqual(summary.root.children[0].rows_removed_by_filter, 990)
        self.assertEqual(summary.root.children[1].heap_fetches, 0)


if __name__ == "__main__":
    unittest.main()
