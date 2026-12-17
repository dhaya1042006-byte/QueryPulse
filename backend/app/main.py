from contextlib import asynccontextmanager
import hashlib
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.advisor import (
    ComparisonMetrics,
    IndexRecommendation,
    QueryWarning,
    generate_recommendations,
    verify_index_specs,
    verify_recommendations,
)
from app.analyzer import PlanSummary, normalize_raw_plan, run_explain
from app.auth import (
    AuthResponse,
    UserOut,
    extract_token,
    get_optional_user,
    init_auth_db,
    login_user,
    logout_token,
    register_user,
    require_user,
)
from app.config import settings
from app.db import (
    DatabaseExecutionError,
    admin_query,
    check_health,
    cleanup_stale_sandboxes,
    close_pools,
    ensure_sandbox_role_grants,
    fetch_column_distinct_counts,
    init_pools,
    validate_schema_name,
)
from app.history import (
    HistoryItemDetail,
    HistoryItemSummary,
    delete_run,
    get_run,
    init_history_db,
    list_runs,
    mask_postgres_url,
    save_run,
)
from app.introspector import (
    SchemaCatalog,
    catalog_to_table_metas,
    introspect_schema,
    run_external_explain,
)
from app.presets import PRESETS, QueryPreset
from app.rewriter import QueryRewriteResult, rewrite_query_ast
from app.security import (
    SqlValidationError,
    parse_and_validate_create_indexes,
    parse_and_validate_ddl,
    parse_and_validate_query,
)
from app.seeder import seed_sandbox_schema


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_history_db()
    init_auth_db()
    init_pools()
    try:
        cleanup_stale_sandboxes()
    except Exception:
        pass
    yield
    close_pools()


app = FastAPI(
    title="SQL Slow-Query Visualizer & Index Advisor",
    version="0.3.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=5, max_length=160)
    password: str = Field(..., min_length=6, max_length=128)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=160)
    password: str = Field(..., min_length=1, max_length=128)


class IntrospectRequest(BaseModel):
    connection_url: str | None = None
    schema_name: str = "public"


class AnalyzeRequest(BaseModel):
    mode: str = Field(default="sandbox", pattern="^(sandbox|external)$")
    ddl: str = Field(default="", max_length=30_000)
    query: str = Field(..., min_length=6, max_length=15_000)
    row_count: int = Field(default=settings.default_rows, ge=1_000, le=settings.max_rows)
    connection_url: str | None = None
    target_schema: str = "public"
    run_title: str | None = None


class AnalyzeResponse(BaseModel):
    run_id: str
    mode: str
    schema_name: str
    connection_label: str
    seeded_tables: dict[str, int]
    catalog: SchemaCatalog
    baseline_plan: PlanSummary
    after_plan: PlanSummary | None = None
    recommendations: list[IndexRecommendation]
    warnings: list[QueryWarning]
    comparison: ComparisonMetrics | None = None
    rewrite: QueryRewriteResult | None = None


class CustomIndexBenchmarkRequest(BaseModel):
    schema_name: str
    query: str = Field(..., min_length=6, max_length=15_000)
    index_sql: str = Field(..., min_length=10, max_length=5_000)
    baseline_plan: PlanSummary


class CustomIndexBenchmarkResponse(BaseModel):
    after_plan: PlanSummary
    comparison: ComparisonMetrics
    tested_indexes: list[str]


@app.post("/api/auth/register", response_model=AuthResponse)
def auth_register(req: RegisterRequest, response: Response) -> AuthResponse:
    try:
        auth_res = register_user(req.name, req.email, req.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    response.set_cookie(
        key="qp_session",
        value=auth_res.token,
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * 24 * 7,
    )
    return auth_res


@app.post("/api/auth/login", response_model=AuthResponse)
def auth_login(req: LoginRequest, response: Response) -> AuthResponse:
    try:
        auth_res = login_user(req.email, req.password)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    response.set_cookie(
        key="qp_session",
        value=auth_res.token,
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * 24 * 7,
    )
    return auth_res


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response) -> dict[str, bool]:
    token = extract_token(request)
    if token:
        logout_token(token)
    response.delete_cookie("qp_session")
    return {"ok": True}


@app.get("/api/auth/me", response_model=UserOut)
def auth_me(request: Request) -> UserOut:
    return require_user(request)


@app.get("/api/health")
def health() -> dict[str, str]:
    try:
        engine = check_health()
        return {"status": "ok", "database": engine}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {exc}") from exc


@app.get("/api/presets", response_model=list[QueryPreset])
def list_presets() -> list[QueryPreset]:
    return PRESETS


@app.post("/api/connections/introspect", response_model=SchemaCatalog)
def introspect_connection(req: IntrospectRequest) -> SchemaCatalog:
    try:
        return introspect_schema(
            schema_name=req.schema_name or "public",
            connection_url=req.connection_url,
        )
    except (DatabaseExecutionError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _schema_exists(schema_name: str) -> dict[str, int] | None:
    validate_schema_name(schema_name)
    exists = admin_query(
        f"SELECT 1 AS ok FROM information_schema.schemata WHERE schema_name = '{schema_name}'"
    )
    if not exists:
        return None
    rows = admin_query(
        f"""
        SELECT c.relname, GREATEST(c.reltuples, 0)::bigint AS row_est
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = '{schema_name}' AND c.relkind = 'r'
        """
    )
    return {str(r["relname"]): int(r["row_est"]) for r in rows}


@app.post("/api/analyze", response_model=AnalyzeResponse)
def analyze_query(req: AnalyzeRequest, request: Request) -> AnalyzeResponse:
    user = get_optional_user(request)
    try:
        query_ast = parse_and_validate_query(req.query)
    except SqlValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        if req.mode == "external":
            if not req.connection_url:
                raise HTTPException(
                    status_code=400, detail="connection_url is required in external mode."
                )
            catalog = introspect_schema(
                schema_name=req.target_schema or "public",
                connection_url=req.connection_url,
            )
            if not catalog.tables:
                raise HTTPException(
                    status_code=400,
                    detail=f"No tables found in schema '{req.target_schema}'.",
                )
            raw_plan = run_external_explain(
                req.connection_url, req.target_schema or "public", req.query
            )
            baseline_plan = normalize_raw_plan(raw_plan)
            tables_meta = catalog_to_table_metas(catalog)
            existing_idx_map = {
                t.name.lower(): [idx.definition for idx in t.indexes]
                for t in catalog.tables
            }

            rewrite = rewrite_query_ast(query_ast)
            effective_ast = (
                parse_and_validate_query(rewrite.rewritten_query)
                if rewrite
                else query_ast
            )
            if rewrite:
                try:
                    rw_raw = run_external_explain(
                        req.connection_url,
                        req.target_schema or "public",
                        rewrite.rewritten_query,
                    )
                    rewrite.rewritten_only_ms = normalize_raw_plan(rw_raw).execution_time_ms
                except DatabaseExecutionError:
                    pass

            distinct_counts = fetch_column_distinct_counts(
                req.target_schema or "public", connection_url=req.connection_url
            )
            recommendations, warnings = generate_recommendations(
                query_ast=effective_ast,
                tables=tables_meta,
                baseline_plan=baseline_plan,
                existing_indexes_by_table=existing_idx_map,
                distinct_counts=distinct_counts,
            )
            schema_name = catalog.schema_name
            seeded_tables = {t.name: t.row_estimate for t in catalog.tables}
            after_plan = None
            comparison = None
            conn_label = mask_postgres_url(req.connection_url)
            stored_ddl = catalog.generated_ddl
        else:
            try:
                tables = parse_and_validate_ddl(req.ddl)
            except SqlValidationError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            cache_key = hashlib.sha256(
                f"{req.ddl.strip()}|{req.row_count}|{req.query.strip()}".encode("utf-8")
            ).hexdigest()[:14]
            schema_name = f"sandbox_{cache_key}"

            existing = _schema_exists(schema_name)
            if existing is not None:
                seeded_tables = existing
            else:
                seeded_tables = seed_sandbox_schema(
                    schema_name=schema_name,
                    tables=tables,
                    query_ast=query_ast,
                    row_count=req.row_count,
                )
                ensure_sandbox_role_grants(schema_name)

            catalog = introspect_schema(schema_name=schema_name, connection_url=None)
            baseline_plan = run_explain(schema_name, req.query, runs=3)
            existing_idx_map = {
                t.name.lower(): [idx.definition for idx in t.indexes]
                for t in catalog.tables
            }
            distinct_counts = fetch_column_distinct_counts(schema_name)

            rewrite = rewrite_query_ast(query_ast)
            effective_ast = (
                parse_and_validate_query(rewrite.rewritten_query)
                if rewrite
                else query_ast
            )
            effective_query = rewrite.rewritten_query if rewrite else req.query

            if rewrite:
                rewrite.rewritten_only_ms = run_explain(
                    schema_name, rewrite.rewritten_query, runs=3
                ).execution_time_ms

            recommendations, warnings = generate_recommendations(
                query_ast=effective_ast,
                tables=tables,
                baseline_plan=baseline_plan,
                existing_indexes_by_table=existing_idx_map,
                distinct_counts=distinct_counts,
            )
            after_plan, comparison, recommendations = verify_recommendations(
                schema_name=schema_name,
                query_sql=effective_query,
                recommendations=recommendations,
                baseline_plan=baseline_plan,
            )
            if rewrite and after_plan:
                rewrite.rewritten_with_index_ms = after_plan.execution_time_ms

            conn_label = "Local PGlite Sandbox"
            stored_ddl = req.ddl

    except DatabaseExecutionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unexpected analysis error: {exc}") from exc

    response_obj = AnalyzeResponse(
        run_id="pending",
        mode=req.mode,
        schema_name=schema_name,
        connection_label=conn_label,
        seeded_tables=seeded_tables,
        catalog=catalog,
        baseline_plan=baseline_plan,
        after_plan=after_plan,
        recommendations=recommendations,
        warnings=warnings,
        comparison=comparison,
        rewrite=rewrite,
    )

    saved = save_run(
        mode=req.mode,
        connection_label=conn_label,
        ddl=stored_ddl,
        query=req.query,
        row_count=req.row_count,
        result_payload=response_obj.model_dump(exclude={"run_id"}),
        user_id=user.id if user else None,
        title=req.run_title,
    )
    response_obj.run_id = saved.id
    return response_obj


@app.post("/api/benchmark-index", response_model=CustomIndexBenchmarkResponse)
def benchmark_custom_index(req: CustomIndexBenchmarkRequest) -> CustomIndexBenchmarkResponse:
    """Test user-supplied CREATE INDEX statement(s) against an existing sandbox schema."""
    try:
        parse_and_validate_query(req.query)
        specs = parse_and_validate_create_indexes(req.index_sql)
        validate_schema_name(req.schema_name)
    except (SqlValidationError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        if _schema_exists(req.schema_name) is None:
            raise HTTPException(
                status_code=404,
                detail="Sandbox schema expired or was not found. Re-run the analysis first.",
            )
        after_plan, comparison = verify_index_specs(
            schema_name=req.schema_name,
            query_sql=req.query,
            index_specs=specs,
            baseline_plan=req.baseline_plan,
        )
        if after_plan is None or comparison is None:
            raise HTTPException(status_code=400, detail="No indexes could be benchmarked.")
        return CustomIndexBenchmarkResponse(
            after_plan=after_plan,
            comparison=comparison,
            tested_indexes=[s[2] for s in specs],
        )
    except DatabaseExecutionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/history", response_model=list[HistoryItemSummary])
def get_history(request: Request, limit: int = 40) -> list[HistoryItemSummary]:
    user = get_optional_user(request)
    return list_runs(limit=min(max(limit, 1), 100), user_id=user.id if user else None)


@app.get("/api/history/{run_id}", response_model=HistoryItemDetail)
def get_history_item(run_id: str, request: Request) -> HistoryItemDetail:
    user = get_optional_user(request)
    item = get_run(run_id, user_id=user.id if user else None)
    if item is None:
        raise HTTPException(status_code=404, detail="History entry not found.")
    return item


@app.delete("/api/history/{run_id}")
def delete_history_item(run_id: str, request: Request) -> dict[str, bool]:
    user = get_optional_user(request)
    deleted = delete_run(run_id, user_id=user.id if user else None)
    if not deleted:
        raise HTTPException(status_code=404, detail="History entry not found.")
    return {"deleted": True}
