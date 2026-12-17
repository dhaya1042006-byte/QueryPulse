import unittest

from app.security import (
    SqlValidationError,
    parse_and_validate_create_indexes,
    parse_and_validate_ddl,
    parse_and_validate_query,
)


class TestSqlSecurity(unittest.TestCase):
    def test_valid_ddl_with_fk(self):
        ddl = """
        CREATE TABLE users (id BIGSERIAL PRIMARY KEY, email VARCHAR(120) NOT NULL);
        CREATE TABLE orders (
            id BIGSERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL REFERENCES users(id),
            total NUMERIC(10, 2)
        );
        """
        tables = parse_and_validate_ddl(ddl)
        self.assertEqual([t.name for t in tables], ["users", "orders"])
        fk_col = next(c for c in tables[1].columns if c.name == "user_id")
        self.assertEqual(fk_col.references_table, "users")

    def test_rejects_non_create_table_in_ddl(self):
        with self.assertRaises(SqlValidationError):
            parse_and_validate_ddl("DROP TABLE users;")

    def test_rejects_mutations_and_pg_sleep(self):
        with self.assertRaises(SqlValidationError):
            parse_and_validate_query("DELETE FROM users WHERE id = 1;")
        with self.assertRaises(SqlValidationError):
            parse_and_validate_query("SELECT pg_sleep(5);")
        with self.assertRaises(SqlValidationError):
            parse_and_validate_query("SELECT * INTO evil FROM users;")

    def test_allows_cte_select(self):
        ast = parse_and_validate_query(
            "WITH top_users AS (SELECT id FROM users) SELECT * FROM top_users;"
        )
        self.assertIsNotNone(ast)

    def test_validates_custom_create_index(self):
        specs = parse_and_validate_create_indexes(
            "CREATE INDEX idx_u_email ON public.users (email);"
        )
        self.assertEqual(len(specs), 1)
        self.assertEqual(specs[0][0], "idx_u_email")
        self.assertEqual(specs[0][1], "users")

        with self.assertRaises(SqlValidationError):
            parse_and_validate_create_indexes("DROP INDEX idx_u_email;")


if __name__ == "__main__":
    unittest.main()
