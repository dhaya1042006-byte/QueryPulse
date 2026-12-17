# QueryPulse — PostgreSQL Slow-Query Profiler & Index Workbench

A dynamic PostgreSQL execution-plan profiler, AST query rewriter, and empirical index advisor. Connect any read-only PostgreSQL instance or test schemas locally using the built-in zero-setup **PGlite (PostgreSQL 17)** sandbox.

## Key Features
* **AST Validation & Read-Only Safety (`sqlglot`)**: Validates DDL (`CREATE TABLE` / `CREATE INDEX`) and enforces single read-only `SELECT` / `WITH ... SELECT` queries inside `BEGIN READ ONLY` with `statement_timeout` and `temp_file_limit` caps.
* **Two Database Modes**:
  * **Local Sandbox (Zero Setup)**: Embedded PostgreSQL 17 (`PGlite`) bulk-loads 1,000–250,000 skewed synthetic rows via `COPY` + `VACUUM ANALYZE`.
  * **External PostgreSQL**: Connect any local or cloud Postgres database (`Neon`, `Supabase`, `RDS`), introspect live tables/columns/`pg_indexes`, and clone schemas into the local sandbox to test indexes safely.
* **Auto Query Rewrite**: Semantically equivalent AST rewrites for non-sargable predicates (`EXTRACT(YEAR FROM ...)`, `DATE_TRUNC(...)`, `CAST(... AS DATE)`, `LEFT(col, N)`, `COALESCE(...)`), with 1-click editor apply and live timing comparison.
* **Cardinality-Aware ESR Index Advisor**: Uses `pg_stats.n_distinct` selectivity + ESR (`Equality → Sort → Range`), `LOWER()`/`UPPER()` expression indexes, covering `INCLUDE (...)` indexes, and partial `WHERE ... IS NULL` indexes—skipping any index already present in `pg_indexes`.
* **Empirical Multi-Run Verification**: Benchmarks candidate index variants across median-of-3 `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` runs, measuring execution time, 8KB buffer reads, `Heap Fetches`, `Rows Removed by Filter`, and `pg_relation_size`.
* **Interactive Workbench UI**: React Flow execution tree, sortable Operator Table, Raw JSON viewer, Interactive Custom Index Sandbox, `.sql` (`CREATE INDEX CONCURRENTLY`) export, and SQLite-backed user login + per-user run history.

## Project Structure
```
├── pglite-db/                # Embedded PostgreSQL 17 HTTP bridge (zero external DB needed)
├── backend/
│   ├── app/
│   │   ├── main.py           # FastAPI routes (auth, introspect, analyze, benchmark, history)
│   │   ├── auth.py           # PBKDF2-SHA256 user auth + SQLite session tokens
│   │   ├── db.py             # PGlite & external Postgres adapter + VACUUM ANALYZE + pg_stats
│   │   ├── security.py       # sqlglot AST allowlisting
│   │   ├── seeder.py         # Synthetic data generator + Postgres COPY loader
│   │   ├── rewriter.py       # Deterministic AST sargable query rewriter
│   │   ├── analyzer.py       # EXPLAIN JSON normalizer + exclusive-time + median runner
│   │   ├── advisor.py        # ESR/pg_stats index recommender + empirical verifier
│   │   └── history.py        # SQLite user-scoped run history
│   └── tests/                # Unit tests (security, rewriter, analyzer, advisor)
├── frontend/                 # Next.js 15 + Tailwind + React Flow monochrome workbench
├── docker-compose.yml        # Optional PostgreSQL 16 Docker setup
└── start-local.ps1           # Windows launcher for PGlite + FastAPI + Next.js
```

## Quick Start (Zero-Setup PGlite Mode)

1. **Install dependencies:**
   ```powershell
   cd pglite-db; npm install
   cd ..\backend; python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt
   cd ..\frontend; npm install
   ```
2. **Start all 3 services:**
   ```powershell
   .\start-local.ps1
   ```
   Open `http://localhost:3000`.

## Running Backend Tests
```powershell
cd backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
