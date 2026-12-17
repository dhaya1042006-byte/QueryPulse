from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any
from urllib.parse import urlparse, urlunparse
import uuid

from pydantic import BaseModel

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "workbench.db"


class HistoryItemSummary(BaseModel):
    id: str
    created_at: str
    title: str
    mode: str  # "sandbox" | "external"
    connection_label: str
    query: str
    before_ms: float
    after_ms: float | None = None
    speedup_factor: float | None = None


class HistoryItemDetail(HistoryItemSummary):
    ddl: str
    row_count: int
    result_json: dict[str, Any]


def mask_postgres_url(url: str) -> str:
    """Return a display-safe Postgres URI with credentials stripped."""
    try:
        parsed = urlparse(url.strip())
        host = parsed.hostname or "localhost"
        port = f":{parsed.port}" if parsed.port else ""
        user = f"{parsed.username}@" if parsed.username else ""
        db_name = parsed.path or "/postgres"
        return urlunparse((parsed.scheme or "postgresql", f"{user}{host}{port}", db_name, "", "", ""))
    except Exception:
        return "postgresql://***"


def _get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_history_db() -> None:
    with _get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS query_runs (
                id TEXT PRIMARY KEY,
                user_id TEXT,
                created_at TEXT NOT NULL,
                title TEXT NOT NULL,
                mode TEXT NOT NULL,
                connection_label TEXT NOT NULL,
                ddl TEXT NOT NULL,
                query TEXT NOT NULL,
                row_count INTEGER NOT NULL,
                before_ms REAL NOT NULL,
                after_ms REAL,
                speedup_factor REAL,
                result_json TEXT NOT NULL
            )
            """
        )
        # Migrate older workbench.db tables missing user_id
        cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(query_runs)").fetchall()
        }
        if "user_id" not in cols:
            conn.execute("ALTER TABLE query_runs ADD COLUMN user_id TEXT")
        conn.commit()


def _derive_title(query_sql: str) -> str:
    collapsed = " ".join(query_sql.strip().split())
    return collapsed[:72] + ("..." if len(collapsed) > 72 else "")


def save_run(
    *,
    mode: str,
    connection_label: str,
    ddl: str,
    query: str,
    row_count: int,
    result_payload: dict[str, Any],
    user_id: str | None = None,
    title: str | None = None,
) -> HistoryItemSummary:
    run_id = uuid.uuid4().hex[:12]
    created_at = datetime.now(timezone.utc).isoformat()
    run_title = title.strip() if title and title.strip() else _derive_title(query)

    baseline = result_payload.get("baseline_plan") or {}
    comparison = result_payload.get("comparison") or {}
    before_ms = float(baseline.get("execution_time_ms") or 0.0)
    after_ms = (
        float(comparison["after_execution_ms"])
        if comparison.get("after_execution_ms") is not None
        else None
    )
    speedup = (
        float(comparison["speedup_factor"])
        if comparison.get("speedup_factor") is not None
        else None
    )

    with _get_conn() as conn:
        conn.execute(
            """
            INSERT INTO query_runs (
                id, user_id, created_at, title, mode, connection_label,
                ddl, query, row_count, before_ms, after_ms, speedup_factor, result_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                user_id,
                created_at,
                run_title,
                mode,
                connection_label,
                ddl,
                query,
                row_count,
                before_ms,
                after_ms,
                speedup,
                json.dumps(result_payload),
            ),
        )
        conn.commit()

    return HistoryItemSummary(
        id=run_id,
        created_at=created_at,
        title=run_title,
        mode=mode,
        connection_label=connection_label,
        query=query,
        before_ms=before_ms,
        after_ms=after_ms,
        speedup_factor=speedup,
    )


def list_runs(limit: int = 40, user_id: str | None = None) -> list[HistoryItemSummary]:
    with _get_conn() as conn:
        if user_id:
            rows = conn.execute(
                """
                SELECT id, created_at, title, mode, connection_label,
                       query, before_ms, after_ms, speedup_factor
                FROM query_runs
                WHERE user_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, created_at, title, mode, connection_label,
                       query, before_ms, after_ms, speedup_factor
                FROM query_runs
                WHERE user_id IS NULL
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    return [HistoryItemSummary(**dict(r)) for r in rows]


def get_run(run_id: str, user_id: str | None = None) -> HistoryItemDetail | None:
    with _get_conn() as conn:
        if user_id:
            row = conn.execute(
                "SELECT * FROM query_runs WHERE id = ? AND user_id = ?",
                (run_id, user_id),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM query_runs WHERE id = ? AND user_id IS NULL",
                (run_id,),
            ).fetchone()
    if row is None:
        return None
    data = dict(row)
    data["result_json"] = json.loads(data["result_json"])
    return HistoryItemDetail(**data)


def delete_run(run_id: str, user_id: str | None = None) -> bool:
    with _get_conn() as conn:
        if user_id:
            cur = conn.execute(
                "DELETE FROM query_runs WHERE id = ? AND user_id = ?",
                (run_id, user_id),
            )
        else:
            cur = conn.execute(
                "DELETE FROM query_runs WHERE id = ? AND user_id IS NULL",
                (run_id,),
            )
        conn.commit()
        return cur.rowcount > 0
