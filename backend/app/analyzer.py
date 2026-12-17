from statistics import median
from typing import Any

from pydantic import BaseModel

from app.db import run_explain_json


class PlanNode(BaseModel):
    id: str
    node_type: str
    relation_name: str | None = None
    alias: str | None = None
    index_name: str | None = None
    filter: str | None = None
    index_cond: str | None = None
    hash_cond: str | None = None
    join_type: str | None = None
    sort_key: list[str] = []
    startup_cost: float = 0.0
    total_cost: float = 0.0
    plan_rows: int = 0
    actual_rows: int = 0
    actual_loops: int = 1
    rows_removed_by_filter: int = 0
    heap_fetches: int | None = None
    inclusive_time_ms: float = 0.0
    exclusive_time_ms: float = 0.0
    time_percent: float = 0.0
    shared_hit_blocks: int = 0
    shared_read_blocks: int = 0
    temp_written_blocks: int = 0
    is_cardinality_mismatch: bool = False
    is_bottleneck: bool = False
    children: list["PlanNode"] = []


class PlanSummary(BaseModel):
    execution_time_ms: float
    planning_time_ms: float
    total_buffers_hit: int
    total_buffers_read: int
    total_temp_blocks: int
    median_runs: int = 1
    min_execution_ms: float | None = None
    max_execution_ms: float | None = None
    root: PlanNode
    raw_plan: dict[str, Any]


def _build_node(
    raw: dict[str, Any],
    counter: list[int],
    total_exec_ms: float,
) -> PlanNode:
    counter[0] += 1
    node_id = f"node_{counter[0]}"

    raw_children = raw.get("Plans") or []
    children = [_build_node(child, counter, total_exec_ms) for child in raw_children]

    loops = int(raw.get("Actual Loops") or 1)
    inclusive_ms = float(raw.get("Actual Total Time") or 0.0) * loops
    children_inclusive_ms = sum(c.inclusive_time_ms for c in children)
    exclusive_ms = max(0.0, inclusive_ms - children_inclusive_ms)

    denom = total_exec_ms if total_exec_ms > 0 else max(inclusive_ms, 0.01)
    time_pct = min(100.0, round((exclusive_ms / denom) * 100.0, 1))

    plan_rows = int(raw.get("Plan Rows") or 0)
    actual_rows = int(raw.get("Actual Rows") or 0)
    rows_removed = int(raw.get("Rows Removed by Filter") or 0)

    max_rows = max(plan_rows, actual_rows)
    min_rows = max(1, min(plan_rows, actual_rows))
    is_mismatch = max_rows >= 500 and (max_rows / min_rows) >= 10.0

    node_type = str(raw.get("Node Type") or "Unknown")
    is_bottleneck = time_pct >= 25.0 or (
        node_type == "Seq Scan" and (actual_rows + rows_removed) >= 10_000
    )

    sort_key_raw = raw.get("Sort Key") or []
    sort_key = (
        [str(k) for k in sort_key_raw]
        if isinstance(sort_key_raw, list)
        else [str(sort_key_raw)]
    )
    heap_fetches = (
        int(raw["Heap Fetches"]) if raw.get("Heap Fetches") is not None else None
    )

    return PlanNode(
        id=node_id,
        node_type=node_type,
        relation_name=raw.get("Relation Name"),
        alias=raw.get("Alias"),
        index_name=raw.get("Index Name"),
        filter=raw.get("Filter"),
        index_cond=raw.get("Index Cond"),
        hash_cond=raw.get("Hash Cond"),
        join_type=raw.get("Join Type"),
        sort_key=sort_key,
        startup_cost=float(raw.get("Startup Cost") or 0.0),
        total_cost=float(raw.get("Total Cost") or 0.0),
        plan_rows=plan_rows,
        actual_rows=actual_rows,
        actual_loops=loops,
        rows_removed_by_filter=rows_removed,
        heap_fetches=heap_fetches,
        inclusive_time_ms=round(inclusive_ms, 3),
        exclusive_time_ms=round(exclusive_ms, 3),
        time_percent=time_pct,
        shared_hit_blocks=int(raw.get("Shared Hit Blocks") or 0),
        shared_read_blocks=int(raw.get("Shared Read Blocks") or 0),
        temp_written_blocks=int(raw.get("Temp Written Blocks") or 0),
        is_cardinality_mismatch=is_mismatch,
        is_bottleneck=is_bottleneck,
        children=children,
    )


def _sum_buffers(node: PlanNode) -> tuple[int, int, int]:
    hit = node.shared_hit_blocks
    read = node.shared_read_blocks
    temp = node.temp_written_blocks
    for child in node.children:
        c_hit, c_read, c_temp = _sum_buffers(child)
        hit += c_hit
        read += c_read
        temp += c_temp
    return hit, read, temp


def normalize_raw_plan(top: dict[str, Any]) -> PlanSummary:
    """Normalize raw PostgreSQL EXPLAIN (FORMAT JSON) payload into PlanSummary."""
    exec_ms = float(top.get("Execution Time") or 0.0)
    plan_ms = float(top.get("Planning Time") or 0.0)
    raw_root = top["Plan"]

    root = _build_node(raw_root, [0], exec_ms)
    hit, read, temp = _sum_buffers(root)

    return PlanSummary(
        execution_time_ms=round(exec_ms, 3),
        planning_time_ms=round(plan_ms, 3),
        total_buffers_hit=hit,
        total_buffers_read=read,
        total_temp_blocks=temp,
        root=root,
        raw_plan=top,
    )


def run_explain(schema_name: str, query_sql: str, runs: int = 1) -> PlanSummary:
    """Execute EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) and take median timing across runs."""
    n_runs = max(1, min(runs, 5))
    summaries = [
        normalize_raw_plan(run_explain_json(schema_name, query_sql))
        for _ in range(n_runs)
    ]
    if n_runs == 1:
        return summaries[0]

    ordered = sorted(summaries, key=lambda s: s.execution_time_ms)
    med_summary = ordered[len(ordered) // 2]
    times = [s.execution_time_ms for s in summaries]
    med_val = round(float(median(times)), 3)

    return med_summary.model_copy(
        update={
            "execution_time_ms": med_val,
            "median_runs": n_runs,
            "min_execution_ms": min(times),
            "max_execution_ms": max(times),
        }
    )
