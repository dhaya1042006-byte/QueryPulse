# QueryPulse — PostgreSQL Slow-Query Profiler & Index Workbench

**QueryPulse** is an interactive PostgreSQL query profiler, deterministic SQL rewriter, and empirical index advisor. Instead of guessing from raw `EXPLAIN ANALYZE` text or deploying blind indexes, developers can inspect visual execution trees, rewrite non-sargable predicates, and **verify before-and-after speedups** across real or synthesized datasets.

---

## Why QueryPulse?

1. **Small dev tables hide production bottlenecks:** A query that finishes in milliseconds on 50 local rows often degrades into full-table `Seq Scan`s and memory/disk `Sort`s at 100k+ rows.
2. **Raw `EXPLAIN ANALYZE` output is dense:** Identifying whether time is spent in a parent `Nested Loop`, a child `Seq Scan`, or repeated inner loops requires normalizing cumulative timings and loop multipliers.
3. **Index column order is non-trivial:** Picking the wrong column order—or wrapping a column in a non-sargable function like `EXTRACT(YEAR FROM created_at)`—causes PostgreSQL to ignore the index while still paying storage and write-amplification costs.

QueryPulse automates the entire profiling and verification loop inside an isolated read-only workbench.

---

## Key Features

### Dual Database Modes
* **Local Sandbox (Zero External DB Required):** Runs an embedded **PostgreSQL 17 (`PGlite`)** bridge (`pglite-db/server.mjs`), bulk-loading `1,000`–`250,000` skewed synthetic rows via PostgreSQL `COPY` and `VACUUM ANALYZE`.
* **External PostgreSQL Connections:** Connect to any local or cloud PostgreSQL instance (Neon, Supabase, RDS). Queries execute strictly inside `BEGIN READ ONLY` with `statement_timeout` caps. Connection credentials remain in memory only and are masked in saved history.
* **Live Schema Explorer & Clone to Sandbox:** Dynamically introspects `pg_class`, `pg_attribute`, and `pg_indexes` to display tables, types, primary keys, row estimates, and existing indexes—with 1-click **Clone to Sandbox** to benchmark indexes safely without touching production.

### AST-Driven Index Advisor & Auto Query Rewrite
* **Auto Query Rewrite (`rewriter.py`):** Uses `sqlglot` AST transformations to perform semantically equivalent sargable rewrites in `WHERE` clauses, benchmarking `Original → Rewrite Only → Rewrite + Index` and letting users apply the optimized SQL in 1 click.
* **Cardinality-Aware ESR/ERS Selection (`advisor.py`):**
  * Queries `pg_stats.n_distinct` so high-cardinality equality filters are placed ahead of low-cardinality columns.
  * Applies **ESR** (`Equality → Sort → Range`) ordering, `GROUP BY` alignment, `IN (...)` support, `LOWER()` / `UPPER()` expression indexes, covering `INCLUDE (...)` indexes, and partial `WHERE ... IS NULL` indexes.
  * Parses `pg_indexes.indexdef` (handling nested expression parentheses) so already-covered indexes are not re-recommended.
  * Benchmarks alternative column orderings (**ESR vs. ERS**) when both range and separate `ORDER BY` predicates exist and selects the empirically fastest candidate.

### Empirical Verification & Plan Inspection
* **Median-of-3 Benchmarking:** Executes 3 `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` passes in the sandbox and reports the median execution time alongside `Before vs. After` buffer pages touched and `pg_relation_size` index storage cost.
* **3-Tab Execution Inspector:**
  * **Visual Tree (`PlanTree.tsx`):** Interactive React Flow execution DAG highlighting bottlenecks, cardinality estimate mismatches (`10x+`), and clickable nodes.
  * **Operator Table (`OperatorTable.tsx`):** Sortable breakdown of every operator by exclusive ms, time share, actual vs. estimated rows, and buffer blocks.
  * **Raw JSON:** Full PostgreSQL `EXPLAIN` JSON output.
* **Node Inspector:** Displays exclusive/inclusive ms, `Shared Hit / Read` blocks, `Rows Removed by Filter`, `Heap Fetches` (confirming `0` heap fetches on `Index Only Scan`s), and `Temp Written Blocks`.
* **Interactive Custom Index Sandbox:** Edit or write custom `CREATE INDEX` statements and benchmark them live against the baseline plan.
* **Migration Export & User-Scoped History:** Export `CREATE INDEX CONCURRENTLY ...;` `.sql` migrations, and create an account (`PBKDF2-HMAC-SHA256`) to persist personal query profiles in SQLite (`backend/data/workbench.db`).

---

## Architecture

```mermaid
flowchart LR
    UI["Next.js Workbench UI (React Flow + Tailwind)"] -->|REST JSON| API["FastAPI Backend"]
    API --> Guard["sqlglot AST Validator (SELECT / CREATE TABLE / CREATE INDEX)"]
    API --> Auth["SQLite Auth & Scoped History (workbench.db)"]
    API --> Rewriter["AST Query Rewriter (rewriter.py)"]
    API --> Advisor["ESR / pg_stats Index Advisor (advisor.py)"]
    API --> Seeder["Synthetic COPY Seeder + VACUUM ANALYZE"]
    Seeder --> PG["Embedded PGlite PG 17 (:5435) or External PostgreSQL"]
    API --> Normalizer["EXPLAIN JSON Normalizer (Exclusive Time + Median-of-3)"]
    PG --> Normalizer
```

---

## How It Works Under the Hood

### 1. Exclusive Time & Loop Normalization (`backend/app/analyzer.py`)
PostgreSQL reports `Actual Total Time` as **cumulative** (including child nodes) and **averaged per loop**. For nodes executed multiple times inside a `Nested Loop`:

$$\text{Inclusive Time} = \text{Actual Total Time} \times \text{Actual Loops}$$
$$\text{Exclusive Time} = \max\Big(0,\ \text{Inclusive Time} - \sum \text{Child Inclusive Time}\Big)$$

This prevents misattributing a slow child table scan to its parent join node.

### 2. Deterministic Sargable Rewrites (`backend/app/rewriter.py`)

| Pattern Detected | Rewritten Predicate | Why It Helps |
|---|---|---|
| `EXTRACT(YEAR FROM col) = 2026` | `col >= '2026-01-01' AND col < '2027-01-01'` | Unlocks B-tree range seeks on timestamp columns |
| `DATE_TRUNC('month', col) = '2026-06-01'` | `col >= '2026-06-01' AND col < '2026-07-01'` | Eliminates per-row truncation calls |
| `col::date = '2026-06-01'` / `CAST(col AS DATE)` | `col >= '2026-06-01' AND col < '2026-06-02'` | Removes cast wrapper blocking index usage |
| `LEFT(col, 3) = 'INV'` | `col LIKE 'INV%'` | Enables prefix range/pattern scans |
| `COALESCE(col, 'none') = 'paid'` | `col = 'paid'` | Unwraps redundant fallback when values differ |

### 3. Security & Sandbox Isolation
* **AST Allowlisting (`backend/app/security.py`):** Parses SQL with `sqlglot` before execution; rejects DDL mutations (`DROP`, `ALTER`, `TRUNCATE`), DML (`INSERT`, `UPDATE`, `DELETE`), `SELECT INTO`, and dangerous system functions (`pg_sleep`, `pg_read_file`, `dblink`, `lo_*`, etc.).
* **Database Guardrails (`backend/app/db.py`, `backend/app/introspector.py`):** Queries run inside `BEGIN READ ONLY` with `SET LOCAL ROLE sandbox_reader` (in sandbox mode), `statement_timeout = 3000ms`, `lock_timeout = 500ms`, and `temp_file_limit = 50MB`.
* **Authentication (`backend/app/auth.py`):** Passwords hashed per user with random 16-byte salts and `PBKDF2-HMAC-SHA256` (`200,000` iterations), verified in constant time via `hmac.compare_digest`.

---

## Observed Local Benchmarks

Measured locally against the embedded PostgreSQL 17 (`PGlite`) sandbox:

| Scenario | Rows | Before | After | Speedup | Plan / Index Result |
|---|---:|---:|---:|---:|---|
| `sales` (`WHERE status = 'paid' AND tenant_id = 42 ORDER BY amount DESC LIMIT 25`) | 40,000 | 12.816 ms | 0.141 ms | **90.9x** | Reordered via `pg_stats` to `(tenant_id, status, amount DESC) INCLUDE (id)` → `Index Only Scan`, `Heap Fetches: 0` |
| `audit_logs` (`WHERE org_id = 12 AND action = 'login' ORDER BY created_at DESC LIMIT 25`) | 30,000 | 8.424 ms | 0.279 ms | **30.2x** | Auto ESR composite vs. manual `(org_id, created_at DESC)` (`0.691 ms`, `12.2x`) |
| `invoices` (`EXTRACT(YEAR FROM created_at) = 2026` + `deleted_at IS NULL`) | 40,000 | 8.090 ms | 0.347 ms | **23.3x** | Auto-rewrote year filter to range + partial covering index `WHERE deleted_at IS NULL` |

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Health check and active database engine status |
| `GET` | `/api/presets` | Optional starter SQL schema & query templates |
| `POST` | `/api/auth/register` | Create user account and issue session token |
| `POST` | `/api/auth/login` | Authenticate user and set `qp_session` cookie / token |
| `POST` | `/api/auth/logout` | Revoke active session token |
| `GET` | `/api/auth/me` | Return current authenticated user profile |
| `POST` | `/api/connections/introspect` | Introspect tables, columns, row estimates, and `pg_indexes` |
| `POST` | `/api/analyze` | Profile query, rewrite non-sargable predicates, advise & benchmark indexes |
| `POST` | `/api/benchmark-index` | Benchmark custom user-supplied `CREATE INDEX` statements in sandbox |
| `GET` | `/api/history` | List saved query runs scoped to current user/guest |
| `GET` | `/api/history/{run_id}` | Fetch full saved run details and execution plans |
| `DELETE` | `/api/history/{run_id}` | Delete a saved run from history |

---

## Tech Stack & Project Structure

| Layer | Technology |
|---|---|
| **Frontend** | Next.js 15, React 19, TypeScript, Tailwind CSS, `@xyflow/react`, `lucide-react` |
| **Backend** | Python 3.14, FastAPI, Pydantic v2, `sqlglot`, `psycopg` (v3), SQLite |
| **Sandbox DB** | Embedded PostgreSQL 17 (`@electric-sql/pglite`) or Docker PostgreSQL 16 |

```text
├── pglite-db/
│   ├── package.json
│   └── server.mjs                # Embedded PostgreSQL 17 HTTP bridge (:5435)
├── backend/
│   ├── requirements.txt
│   ├── init.sql                  # Least-privilege sandbox_reader role setup
│   ├── app/
│   │   ├── main.py               # FastAPI routes and request lifecycle
│   │   ├── auth.py               # PBKDF2-SHA256 auth and SQLite sessions
│   │   ├── config.py             # Environment configuration (Pydantic Settings)
│   │   ├── db.py                 # PGlite & Postgres adapters, VACUUM ANALYZE, pg_stats
│   │   ├── introspector.py       # Live schema & pg_indexes catalog introspection
│   │   ├── security.py           # sqlglot AST allowlist for DDL, SELECT, CREATE INDEX
│   │   ├── seeder.py             # Literal-aware skewed data generator + COPY loader
│   │   ├── rewriter.py           # Deterministic AST sargable query rewriter
│   │   ├── analyzer.py           # EXPLAIN JSON normalizer + median-of-3 runner
│   │   ├── advisor.py            # ESR/ERS index recommender + empirical verifier
│   │   ├── history.py            # SQLite per-user run persistence
│   │   └── presets.py            # Starter slow-query templates
│   └── tests/                    # Unit tests (security, rewriter, analyzer, advisor)
├── frontend/
│   └── src/
│       ├── app/                  # Monochrome App Router page, layout, global CSS
│       ├── components/           # PlanTree, OperatorTable, ComparisonCard, AdvisorPanel, RewritePanel, AuthModal, ConnectionModal
│       └── types/analyzer.ts
├── docker-compose.yml            # Optional PostgreSQL 16 Docker setup
├── .env.example                  # Sample environment variables
└── start-local.ps1               # Windows launcher for PGlite, FastAPI, and Next.js
```

---

## Getting Started

### Option A: Zero-Setup Local Mode (Embedded PGlite PostgreSQL 17)

1. **Install dependencies:**
   ```powershell
   # 1. Embedded PostgreSQL bridge
   cd pglite-db
   npm install

   # 2. FastAPI backend
   cd ..\backend
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r requirements.txt

   # 3. Next.js frontend
   cd ..\frontend
   npm install
   ```

2. **Launch all 3 services (`:5435`, `:8000`, `:3000`):**
   ```powershell
   cd ..
   .\start-local.ps1
   ```
   Open **`http://localhost:3000`**.

### Option B: External / Docker PostgreSQL 16 Mode

1. Copy `.env.example` to `.env` and set `DB_BACKEND=postgres`.
2. Start PostgreSQL 16:
   ```bash
   docker compose up -d
   ```
3. Run the backend (`uvicorn app.main:app --port 8000`) and frontend (`npm run dev`).

---

## Running Tests & Type Checks

```powershell
# Backend unit tests (13 tests covering AST security, rewriter, plan normalizer, and advisor)
cd backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Frontend TypeScript check
cd ..\frontend
npx tsc --noEmit
```

---

## Roadmap
* **Multi-Query Workload Optimizer:** Consolidate overlapping index recommendations across `pg_stat_statements` batches.
* **`HypoPG` Integration:** Zero-disk hypothetical index evaluation directly against connected external PostgreSQL servers.
* **CI/CD CLI:** Automated PR check flagging non-sargable queries and missing indexes before deployment.
