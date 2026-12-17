"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Clock,
  Database,
  Download,
  FileCode2,
  History,
  KeyRound,
  Loader2,
  LogIn,
  LogOut,
  Play,
  Plug,
  Server,
  Table2,
  Trash2,
  Upload,
  User as UserIcon,
} from "lucide-react";
import AdvisorPanel from "@/components/AdvisorPanel";
import AuthModal from "@/components/AuthModal";
import ComparisonCard from "@/components/ComparisonCard";
import ConnectionModal from "@/components/ConnectionModal";
import OperatorTable from "@/components/OperatorTable";
import PlanTree from "@/components/PlanTree";
import RewritePanel from "@/components/RewritePanel";
import type {
  AnalyzeResponse,
  AuthResponse,
  CustomIndexBenchmarkResponse,
  HistoryItemDetail,
  HistoryItemSummary,
  PlanNodeData,
  QueryPreset,
  SchemaCatalog,
  UserOut,
} from "@/types/analyzer";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

function formatShortTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export default function WorkbenchPage() {
  const [mode, setMode] = useState<"sandbox" | "external">("sandbox");
  const [dbStatus, setDbStatus] = useState<string>("checking...");

  const [connModalOpen, setConnModalOpen] = useState(false);
  const [externalUrl, setExternalUrl] = useState("");
  const [externalSchema, setExternalSchema] = useState("public");
  const [activeCatalog, setActiveCatalog] = useState<SchemaCatalog | null>(null);

  const [ddl, setDdl] = useState<string>("");
  const [query, setQuery] = useState<string>("");
  const [rowCount, setRowCount] = useState<number>(100000);
  const [editorTab, setEditorTab] = useState<"query" | "ddl">("query");

  const [sidebarTab, setSidebarTab] = useState<"schema" | "history">("schema");
  const [expandedTables, setExpandedTables] = useState<Record<string, boolean>>({});
  const [history, setHistory] = useState<HistoryItemSummary[]>([]);

  const [templates, setTemplates] = useState<QueryPreset[]>([]);
  const [templatesOpen, setTemplatesOpen] = useState(false);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AnalyzeResponse | null>(null);
  const [activePlanView, setActivePlanView] = useState<"before" | "after">("before");
  const [inspectorTab, setInspectorTab] = useState<"tree" | "table" | "json">("tree");
  const [selectedNode, setSelectedNode] = useState<PlanNodeData | null>(null);

  const [benchmarking, setBenchmarking] = useState(false);
  const [benchmarkError, setBenchmarkError] = useState<string | null>(null);

  const [authToken, setAuthToken] = useState<string | null>(null);
  const [currentUser, setCurrentUser] = useState<UserOut | null>(null);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<"login" | "register">("login");

  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const getAuthHeaders = useCallback(
    (tokenOverride?: string | null): Record<string, string> => {
      const tok = tokenOverride !== undefined ? tokenOverride : authToken;
      return tok ? { Authorization: `Bearer ${tok}` } : {};
    },
    [authToken]
  );

  const refreshHistory = useCallback(
    async (tokenOverride?: string | null) => {
      try {
        const res = await fetch(`${API_BASE}/api/history`, {
          headers: getAuthHeaders(tokenOverride),
        });
        if (res.ok) {
          const rows = (await res.json()) as HistoryItemSummary[];
          setHistory(rows);
          return rows;
        }
      } catch {
        // Backend might be starting
      }
      return [];
    },
    [getAuthHeaders]
  );

  const loadHistoryRun = useCallback(
    async (runId: string, tokenOverride?: string | null) => {
      try {
        const res = await fetch(`${API_BASE}/api/history/${runId}`, {
          headers: getAuthHeaders(tokenOverride),
        });
        if (!res.ok) return;
        const detail = (await res.json()) as HistoryItemDetail;
        setDdl(detail.ddl);
        setQuery(detail.query);
        setRowCount(detail.row_count);
        setResult(detail.result_json);
        setActiveCatalog(detail.result_json.catalog);
        setActivePlanView(detail.result_json.after_plan ? "after" : "before");
        setSelectedNode(
          detail.result_json.after_plan?.root || detail.result_json.baseline_plan.root
        );
        setError(null);
        setBenchmarkError(null);
      } catch {
        // Ignore load error
      }
    },
    [getAuthHeaders]
  );

  useEffect(() => {
    fetch(`${API_BASE}/api/health`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data?.database) setDbStatus(data.database);
        else setDbStatus("disconnected");
      })
      .catch(() => setDbStatus("disconnected"));

    fetch(`${API_BASE}/api/presets`)
      .then((r) => (r.ok ? r.json() : []))
      .then((data: QueryPreset[]) => setTemplates(data))
      .catch(() => {});

    const storedToken =
      typeof window !== "undefined" ? localStorage.getItem("qp_auth_token") : null;

    const initSessionAndHistory = async () => {
      let activeToken: string | null = null;
      if (storedToken) {
        try {
          const meRes = await fetch(`${API_BASE}/api/auth/me`, {
            headers: { Authorization: `Bearer ${storedToken}` },
          });
          if (meRes.ok) {
            const user = (await meRes.json()) as UserOut;
            activeToken = storedToken;
            setAuthToken(storedToken);
            setCurrentUser(user);
          } else {
            localStorage.removeItem("qp_auth_token");
          }
        } catch {
          // Keep guest state if backend unreachable
        }
      }
      const rows = await refreshHistory(activeToken);
      if (rows.length > 0) {
        loadHistoryRun(rows[0].id, activeToken);
      }
    };

    initSessionAndHistory();
  }, [refreshHistory, loadHistoryRun]);

  const handleAnalyzeWithSql = async (queryOverride?: string) => {
    const activeQuery = queryOverride !== undefined ? queryOverride : query;
    if (!activeQuery.trim()) {
      setError("Enter a SELECT query to profile.");
      return;
    }
    if (mode === "sandbox" && !ddl.trim()) {
      setError("Provide CREATE TABLE DDL (or upload a .sql file) in Sandbox mode.");
      setEditorTab("ddl");
      return;
    }

    setLoading(true);
    setError(null);
    setBenchmarkError(null);
    try {
      const res = await fetch(`${API_BASE}/api/analyze`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...getAuthHeaders(),
        },
        body: JSON.stringify({
          mode,
          ddl,
          query: activeQuery,
          row_count: rowCount,
          connection_url: mode === "external" ? externalUrl : null,
          target_schema: externalSchema,
        }),
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error(body.detail || "Analysis failed.");
      }
      const data = body as AnalyzeResponse;
      setResult(data);
      setActiveCatalog(data.catalog);
      setActivePlanView(data.after_plan ? "after" : "before");
      setSelectedNode(data.after_plan?.root || data.baseline_plan.root);
      await refreshHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to analyze query.");
    } finally {
      setLoading(false);
    }
  };

  const handleAnalyze = () => handleAnalyzeWithSql();

  const handleApplyRewrite = (rewrittenSql: string, runImmediately: boolean) => {
    setQuery(rewrittenSql);
    setEditorTab("query");
    if (runImmediately) {
      handleAnalyzeWithSql(rewrittenSql);
    }
  };

  const handleBenchmarkCustomIndexes = async (indexSql: string) => {
    if (!result) return;
    setBenchmarking(true);
    setBenchmarkError(null);
    try {
      const res = await fetch(`${API_BASE}/api/benchmark-index`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          schema_name: result.schema_name,
          query,
          index_sql: indexSql,
          baseline_plan: result.baseline_plan,
        }),
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error(body.detail || "Custom index benchmark failed.");
      }
      const bench = body as CustomIndexBenchmarkResponse;
      setResult((prev) =>
        prev
          ? {
              ...prev,
              after_plan: bench.after_plan,
              comparison: bench.comparison,
            }
          : prev
      );
      setActivePlanView("after");
      setSelectedNode(bench.after_plan.root);
    } catch (err) {
      setBenchmarkError(
        err instanceof Error ? err.message : "Custom benchmark failed."
      );
    } finally {
      setBenchmarking(false);
    }
  };

  const handleDeleteHistory = async (e: React.MouseEvent, id: string) => {
    e.stopPropagation();
    await fetch(`${API_BASE}/api/history/${id}`, {
      method: "DELETE",
      headers: getAuthHeaders(),
    });
    await refreshHistory();
  };

  const handleAuthenticated = async (auth: AuthResponse) => {
    localStorage.setItem("qp_auth_token", auth.token);
    setAuthToken(auth.token);
    setCurrentUser(auth.user);
    const rows = await refreshHistory(auth.token);
    if (rows.length > 0) {
      loadHistoryRun(rows[0].id, auth.token);
    } else {
      setResult(null);
    }
  };

  const handleLogout = async () => {
    if (authToken) {
      await fetch(`${API_BASE}/api/auth/logout`, {
        method: "POST",
        headers: getAuthHeaders(),
      }).catch(() => {});
    }
    localStorage.removeItem("qp_auth_token");
    setAuthToken(null);
    setCurrentUser(null);
    const rows = await refreshHistory(null);
    if (rows.length > 0) {
      loadHistoryRun(rows[0].id, null);
    } else {
      setResult(null);
    }
  };

  const handleSqlUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setDdl(text);
    setMode("sandbox");
    setEditorTab("ddl");
    e.target.value = "";
  };

  const handleCloneExternalToSandbox = () => {
    if (!activeCatalog?.generated_ddl) return;
    setDdl(activeCatalog.generated_ddl);
    setMode("sandbox");
    setEditorTab("query");
  };

  const handleExportMigrationSql = () => {
    if (!result || result.recommendations.length === 0) return;
    const content = [
      `-- PostgreSQL Index Migration generated on ${new Date().toISOString()}`,
      `-- Source: ${result.connection_label} (${result.schema_name})`,
      ...result.recommendations.map(
        (r) =>
          `\n-- ${r.rationale}\n${r.create_sql.replace(/^CREATE INDEX /i, "CREATE INDEX CONCURRENTLY ")}`
      ),
    ].join("\n");
    const blob = new Blob([content], { type: "text/sql" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `index_migration_${result.run_id}.sql`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const activePlan =
    activePlanView === "after" && result?.after_plan
      ? result.after_plan
      : result?.baseline_plan;

  return (
    <div className="flex min-h-screen flex-col bg-white text-black">
      {/* Top Workbench Bar */}
      <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 border-b border-neutral-200 bg-white/95 px-4 py-3 backdrop-blur-md">
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-neutral-300 bg-neutral-50 text-black">
            <Database className="h-4 w-4" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-sm font-bold tracking-tight text-black sm:text-base">
                QueryPulse Workbench
              </h1>
              <span className="rounded-full border border-neutral-300 bg-neutral-50 px-2 py-0.5 font-mono text-[10px] text-neutral-700">
                {mode === "external" ? "External Postgres" : dbStatus}
              </span>
            </div>
            <p className="text-[11px] text-neutral-500">
              PostgreSQL Execution Plan Profiler &amp; Index Advisor
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Mode Switcher */}
          <div className="inline-flex rounded-lg border border-neutral-300 bg-neutral-100 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setMode("sandbox")}
              className={`rounded-md px-2.5 py-1 font-medium transition ${
                mode === "sandbox"
                  ? "bg-black text-white"
                  : "text-neutral-600 hover:text-black"
              }`}
            >
              Local Sandbox
            </button>
            <button
              type="button"
              onClick={() => {
                if (!externalUrl) setConnModalOpen(true);
                else setMode("external");
              }}
              className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
                mode === "external"
                  ? "bg-black text-white"
                  : "text-neutral-600 hover:text-black"
              }`}
            >
              <Plug className="h-3 w-3" />
              External DB
            </button>
          </div>

          <button
            type="button"
            onClick={() => setConnModalOpen(true)}
            className="rounded-lg border border-neutral-300 bg-white px-2.5 py-1.5 text-xs text-neutral-800 hover:border-black hover:text-black"
          >
            {externalUrl ? "Change DB" : "Connect Postgres"}
          </button>

          {/* Optional Starter Templates Menu */}
          <div className="relative">
            <button
              type="button"
              onClick={() => setTemplatesOpen((v) => !v)}
              className="inline-flex items-center gap-1 rounded-lg border border-neutral-300 bg-white px-2.5 py-1.5 text-xs text-neutral-800 hover:border-black hover:text-black"
            >
              <span>Templates</span>
              <ChevronDown className="h-3.5 w-3.5" />
            </button>
            {templatesOpen && (
              <div className="absolute right-0 mt-1.5 w-72 rounded-xl border border-neutral-300 bg-white p-1.5 shadow-xl">
                {templates.length === 0 ? (
                  <div className="px-3 py-2 text-xs text-neutral-500">
                    No templates loaded
                  </div>
                ) : (
                  templates.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => {
                        setMode("sandbox");
                        setDdl(t.ddl);
                        setQuery(t.query);
                        setRowCount(t.row_count);
                        setTemplatesOpen(false);
                      }}
                      className="w-full rounded-lg px-3 py-2 text-left hover:bg-neutral-100"
                    >
                      <div className="text-xs font-semibold text-black">
                        {t.title}
                      </div>
                      <div className="mt-0.5 text-[11px] text-neutral-500">
                        {t.tag}
                      </div>
                    </button>
                  ))
                )}
              </div>
            )}
          </div>

          {result && result.recommendations.length > 0 && (
            <button
              type="button"
              onClick={handleExportMigrationSql}
              className="inline-flex items-center gap-1.5 rounded-lg border border-neutral-300 bg-white px-2.5 py-1.5 text-xs text-black hover:border-black"
            >
              <Download className="h-3.5 w-3.5" />
              Export .sql
            </button>
          )}

          <button
            type="button"
            onClick={handleAnalyze}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-black px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-neutral-800 disabled:opacity-60"
          >
            {loading ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Profiling...
              </>
            ) : (
              <>
                <Play className="h-3.5 w-3.5 fill-current" />
                Run Profile
              </>
            )}
          </button>

          <div className="h-5 w-px bg-neutral-200" />

          {currentUser ? (
            <div className="flex items-center gap-2">
              <div
                title={currentUser.email}
                className="inline-flex items-center gap-1.5 rounded-lg border border-neutral-300 bg-neutral-50 px-2.5 py-1.5 text-xs font-medium text-black"
              >
                <UserIcon className="h-3.5 w-3.5" />
                <span className="max-w-[110px] truncate">{currentUser.name}</span>
              </div>
              <button
                type="button"
                onClick={handleLogout}
                className="inline-flex items-center gap-1 rounded-lg border border-neutral-300 bg-white px-2.5 py-1.5 text-xs text-neutral-700 hover:border-black hover:text-black"
              >
                <LogOut className="h-3.5 w-3.5" />
                Sign Out
              </button>
            </div>
          ) : (
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => {
                  setAuthModalMode("login");
                  setAuthModalOpen(true);
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-neutral-300 bg-white px-2.5 py-1.5 text-xs font-medium text-black hover:border-black"
              >
                <LogIn className="h-3.5 w-3.5" />
                Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  setAuthModalMode("register");
                  setAuthModalOpen(true);
                }}
                className="rounded-lg border border-black bg-black px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-neutral-800"
              >
                Sign Up
              </button>
            </div>
          )}
        </div>
      </header>

      {/* Main Layout: Sidebar + Workspace */}
      <div className="flex flex-1 flex-col lg:flex-row">
        {/* Left Sidebar: Schema Explorer + History */}
        <aside className="w-full shrink-0 border-b border-neutral-200 bg-neutral-50 lg:w-72 lg:border-b-0 lg:border-r">
          <div className="grid grid-cols-2 border-b border-neutral-200 text-xs font-medium">
            <button
              type="button"
              onClick={() => setSidebarTab("schema")}
              className={`flex items-center justify-center gap-1.5 py-2.5 transition ${
                sidebarTab === "schema"
                  ? "border-b-2 border-black text-black"
                  : "text-neutral-500 hover:text-black"
              }`}
            >
              <Table2 className="h-3.5 w-3.5" />
              Schema ({activeCatalog?.tables.length || 0})
            </button>
            <button
              type="button"
              onClick={() => setSidebarTab("history")}
              className={`flex items-center justify-center gap-1.5 py-2.5 transition ${
                sidebarTab === "history"
                  ? "border-b-2 border-black text-black"
                  : "text-neutral-500 hover:text-black"
              }`}
            >
              <History className="h-3.5 w-3.5" />
              History ({history.length})
            </button>
          </div>

          <div className="max-h-[420px] overflow-y-auto p-3 lg:max-h-[calc(100vh-110px)]">
            {sidebarTab === "schema" ? (
              activeCatalog && activeCatalog.tables.length > 0 ? (
                <div className="space-y-2">
                  <div className="flex items-center justify-between px-1 text-[11px] text-neutral-600">
                    <span className="flex items-center gap-1 truncate">
                      <Server className="h-3 w-3 text-black" />
                      {activeCatalog.schema_name}
                    </span>
                    {mode === "external" && (
                      <button
                        type="button"
                        onClick={handleCloneExternalToSandbox}
                        className="text-black underline hover:text-neutral-600"
                      >
                        Clone to Sandbox
                      </button>
                    )}
                  </div>

                  {activeCatalog.tables.map((t) => {
                    const expanded = expandedTables[t.name] ?? true;
                    return (
                      <div
                        key={t.name}
                        className="rounded-lg border border-neutral-200 bg-white"
                      >
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedTables((prev) => ({
                              ...prev,
                              [t.name]: !expanded,
                            }))
                          }
                          className="flex w-full items-center justify-between px-2.5 py-2 text-left text-xs font-semibold text-black"
                        >
                          <span className="flex items-center gap-1.5 truncate">
                            {expanded ? (
                              <ChevronDown className="h-3.5 w-3.5 text-neutral-500" />
                            ) : (
                              <ChevronRight className="h-3.5 w-3.5 text-neutral-500" />
                            )}
                            {t.name}
                          </span>
                          <span className="font-mono text-[10px] font-normal text-neutral-500">
                            ~{t.row_estimate.toLocaleString()}
                          </span>
                        </button>

                        {expanded && (
                          <div className="border-t border-neutral-200 px-2.5 py-2 text-[11px]">
                            <div className="space-y-1 font-mono">
                              {t.columns.map((c) => (
                                <div
                                  key={c.name}
                                  className="flex items-center justify-between gap-2 text-neutral-800"
                                >
                                  <span className="flex items-center gap-1 truncate">
                                    {c.is_primary_key && (
                                      <KeyRound className="h-2.5 w-2.5 text-black" />
                                    )}
                                    {c.name}
                                  </span>
                                  <span className="shrink-0 text-[10px] text-neutral-500">
                                    {c.data_type}
                                  </span>
                                </div>
                              ))}
                            </div>
                            {t.indexes.length > 0 && (
                              <div className="mt-2 border-t border-neutral-200 pt-1.5">
                                <div className="text-[10px] font-semibold uppercase tracking-wider text-neutral-500">
                                  Existing Indexes
                                </div>
                                {t.indexes.map((idx) => (
                                  <div
                                    key={idx.name}
                                    title={idx.definition}
                                    className="mt-0.5 truncate font-mono text-[10px] text-neutral-700"
                                  >
                                    {idx.name}
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="rounded-xl border border-dashed border-neutral-300 bg-white p-4 text-center text-xs text-neutral-500">
                  No active schema loaded yet. Write or upload{" "}
                  <code className="text-black">CREATE TABLE</code> DDL, connect
                  an external Postgres database, or pick a template.
                </div>
              )
            ) : history.length === 0 ? (
              <div className="rounded-xl border border-dashed border-neutral-300 bg-white p-4 text-center text-xs text-neutral-500">
                No saved query runs yet. Run a profile to persist results to SQLite
                history.
              </div>
            ) : (
              <div className="space-y-2">
                {history.map((item) => {
                  const active = result?.run_id === item.id;
                  return (
                    <div
                      key={item.id}
                      onClick={() => loadHistoryRun(item.id)}
                      className={`group cursor-pointer rounded-lg border p-2.5 transition ${
                        active
                          ? "border-black bg-neutral-100"
                          : "border-neutral-200 bg-white hover:border-neutral-400"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="line-clamp-2 font-mono text-[11px] text-black">
                          {item.title}
                        </div>
                        <button
                          type="button"
                          onClick={(e) => handleDeleteHistory(e, item.id)}
                          className="text-neutral-400 opacity-0 transition hover:text-black group-hover:opacity-100"
                          title="Delete run"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <div className="mt-1.5 flex items-center justify-between text-[10px] text-neutral-500">
                        <span className="flex items-center gap-1">
                          <Clock className="h-2.5 w-2.5" />
                          {formatShortTime(item.created_at)}
                        </span>
                        <span className="font-mono">
                          {item.before_ms.toFixed(1)}ms
                          {item.speedup_factor ? (
                            <span className="ml-1 font-semibold text-black">
                              ({item.speedup_factor}x)
                            </span>
                          ) : null}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </aside>

        {/* Main Content */}
        <div className="flex-1 space-y-6 p-4 sm:p-6">
          {/* SQL Editor Panel */}
          <section className="rounded-xl border border-neutral-200 bg-neutral-50">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-200 px-4 py-2.5">
              <div className="flex items-center gap-1 text-xs font-medium">
                <button
                  type="button"
                  onClick={() => setEditorTab("query")}
                  className={`rounded-md px-2.5 py-1 transition ${
                    editorTab === "query"
                      ? "bg-black text-white"
                      : "text-neutral-600 hover:text-black"
                  }`}
                >
                  SQL Query (SELECT)
                </button>
                {mode === "sandbox" && (
                  <button
                    type="button"
                    onClick={() => setEditorTab("ddl")}
                    className={`rounded-md px-2.5 py-1 transition ${
                      editorTab === "ddl"
                        ? "bg-black text-white"
                        : "text-neutral-600 hover:text-black"
                    }`}
                  >
                    Schema DDL (CREATE TABLE)
                  </button>
                )}
              </div>

              <div className="flex items-center gap-3 text-xs">
                {mode === "sandbox" && (
                  <>
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept=".sql,.txt"
                      onChange={handleSqlUpload}
                      className="hidden"
                    />
                    <button
                      type="button"
                      onClick={() => fileInputRef.current?.click()}
                      className="inline-flex items-center gap-1 rounded-md border border-neutral-300 bg-white px-2.5 py-1 text-[11px] text-black hover:border-black"
                    >
                      <Upload className="h-3 w-3" />
                      Upload .sql
                    </button>
                    <label className="flex items-center gap-1.5 text-[11px] text-neutral-600">
                      <span>Rows:</span>
                      <input
                        type="number"
                        min={1000}
                        max={250000}
                        step={10000}
                        value={rowCount}
                        onChange={(e) =>
                          setRowCount(
                            Math.min(250000, Math.max(1000, Number(e.target.value) || 10000))
                          )
                        }
                        className="w-24 rounded-md border border-neutral-300 bg-white px-2 py-1 font-mono text-xs text-black outline-none focus:border-black"
                      />
                    </label>
                  </>
                )}
              </div>
            </div>

            <div className="p-3">
              {editorTab === "query" || mode === "external" ? (
                <textarea
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                      e.preventDefault();
                      handleAnalyze();
                    }
                  }}
                  rows={7}
                  spellCheck={false}
                  placeholder="SELECT ... FROM ... WHERE ... ORDER BY ... LIMIT 50;"
                  className="w-full rounded-lg border border-neutral-300 bg-white p-3 font-mono text-xs leading-relaxed text-black outline-none focus:border-black"
                />
              ) : (
                <textarea
                  value={ddl}
                  onChange={(e) => setDdl(e.target.value)}
                  rows={9}
                  spellCheck={false}
                  placeholder="CREATE TABLE orders (id BIGSERIAL PRIMARY KEY, ...);"
                  className="w-full rounded-lg border border-neutral-300 bg-white p-3 font-mono text-xs leading-relaxed text-black outline-none focus:border-black"
                />
              )}
            </div>
          </section>

          {error && (
            <div className="rounded-xl border border-black bg-neutral-100 p-3.5 text-xs text-black">
              <strong className="font-semibold">Error: </strong>
              {error}
            </div>
          )}

          {/* Results Dashboard */}
          {result && (
            <div className="space-y-6">
              {result.comparison && (
                <ComparisonCard
                  comparison={result.comparison}
                  medianRuns={result.baseline_plan.median_runs}
                />
              )}

              <div className="grid gap-6 xl:grid-cols-12">
                {/* Execution Plan Inspector */}
                <div className="space-y-3 xl:col-span-7">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="inline-flex rounded-lg border border-neutral-300 bg-neutral-100 p-0.5 text-xs">
                      <button
                        type="button"
                        onClick={() => setInspectorTab("tree")}
                        className={`rounded-md px-2.5 py-1 font-medium ${
                          inspectorTab === "tree"
                            ? "bg-black text-white"
                            : "text-neutral-600 hover:text-black"
                        }`}
                      >
                        Visual Tree
                      </button>
                      <button
                        type="button"
                        onClick={() => setInspectorTab("table")}
                        className={`rounded-md px-2.5 py-1 font-medium ${
                          inspectorTab === "table"
                            ? "bg-black text-white"
                            : "text-neutral-600 hover:text-black"
                        }`}
                      >
                        Operator Table
                      </button>
                      <button
                        type="button"
                        onClick={() => setInspectorTab("json")}
                        className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium ${
                          inspectorTab === "json"
                            ? "bg-black text-white"
                            : "text-neutral-600 hover:text-black"
                        }`}
                      >
                        <FileCode2 className="h-3 w-3" />
                        Raw JSON
                      </button>
                    </div>

                    <div className="inline-flex rounded-lg border border-neutral-300 bg-neutral-100 p-0.5 text-xs">
                      <button
                        type="button"
                        onClick={() => {
                          setActivePlanView("before");
                          setSelectedNode(result.baseline_plan.root);
                        }}
                        className={`rounded-md px-2.5 py-1 font-medium ${
                          activePlanView === "before"
                            ? "bg-neutral-800 text-white"
                            : "text-neutral-600 hover:text-black"
                        }`}
                      >
                        Before ({result.baseline_plan.execution_time_ms.toFixed(1)} ms)
                      </button>
                      {result.after_plan && (
                        <button
                          type="button"
                          onClick={() => {
                            setActivePlanView("after");
                            setSelectedNode(result.after_plan!.root);
                          }}
                          className={`rounded-md px-2.5 py-1 font-medium ${
                            activePlanView === "after"
                              ? "bg-black text-white"
                              : "text-neutral-600 hover:text-black"
                          }`}
                        >
                          After ({result.after_plan.execution_time_ms.toFixed(1)} ms)
                        </button>
                      )}
                    </div>
                  </div>

                  {activePlan && inspectorTab === "tree" && (
                    <PlanTree
                      root={activePlan.root}
                      selectedNodeId={selectedNode?.id}
                      onSelectNode={setSelectedNode}
                    />
                  )}

                  {activePlan && inspectorTab === "table" && (
                    <OperatorTable
                      root={activePlan.root}
                      selectedNodeId={selectedNode?.id}
                      onSelectNode={setSelectedNode}
                    />
                  )}

                  {activePlan && inspectorTab === "json" && (
                    <pre className="max-h-[460px] overflow-auto rounded-xl border border-neutral-200 bg-neutral-50 p-4 font-mono text-[11px] text-black">
                      {JSON.stringify(activePlan.raw_plan || activePlan, null, 2)}
                    </pre>
                  )}

                  {/* Selected Node Inspector */}
                  {selectedNode && (
                    <div className="rounded-xl border border-neutral-200 bg-neutral-50 p-4 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-black">
                          Node Inspector: {selectedNode.node_type}
                        </span>
                        <span className="font-mono text-neutral-600">
                          Cost {selectedNode.startup_cost}..{selectedNode.total_cost}
                        </span>
                      </div>
                      <div className="mt-2.5 grid gap-2 font-mono text-[11px] sm:grid-cols-3 lg:grid-cols-6">
                        <div className="rounded border border-neutral-200 bg-white p-2">
                          <div className="text-neutral-500">Exclusive</div>
                          <div className="font-semibold text-black">
                            {selectedNode.exclusive_time_ms.toFixed(3)} ms
                          </div>
                        </div>
                        <div className="rounded border border-neutral-200 bg-white p-2">
                          <div className="text-neutral-500">Inclusive</div>
                          <div className="font-semibold text-black">
                            {selectedNode.inclusive_time_ms.toFixed(3)} ms
                          </div>
                        </div>
                        <div className="rounded border border-neutral-200 bg-white p-2">
                          <div className="text-neutral-500">Buffers Hit / Read</div>
                          <div className="font-semibold text-black">
                            {selectedNode.shared_hit_blocks} / {selectedNode.shared_read_blocks}
                          </div>
                        </div>
                        <div className="rounded border border-neutral-200 bg-white p-2">
                          <div className="text-neutral-500">Filter Discards</div>
                          <div className="font-semibold text-black">
                            {(selectedNode.rows_removed_by_filter ?? 0).toLocaleString()}
                          </div>
                        </div>
                        <div className="rounded border border-neutral-200 bg-white p-2">
                          <div className="text-neutral-500">Heap Fetches</div>
                          <div className="font-semibold text-black">
                            {selectedNode.heap_fetches !== undefined &&
                            selectedNode.heap_fetches !== null
                              ? selectedNode.heap_fetches.toLocaleString()
                              : "—"}
                          </div>
                        </div>
                        <div className="rounded border border-neutral-200 bg-white p-2">
                          <div className="text-neutral-500">Temp Spill Blks</div>
                          <div className="font-semibold text-black">
                            {selectedNode.temp_written_blocks}
                          </div>
                        </div>
                      </div>
                    </div>
                  )}
                </div>

                {/* Advisor, Auto Rewrite & Custom Index Sandbox */}
                <div className="space-y-4 xl:col-span-5">
                  {result.rewrite && (
                    <RewritePanel
                      rewrite={result.rewrite}
                      originalMs={result.baseline_plan.execution_time_ms}
                      onApplyRewrite={handleApplyRewrite}
                    />
                  )}
                  <AdvisorPanel
                    recommendations={result.recommendations}
                    warnings={result.warnings}
                    mode={result.mode}
                    onBenchmarkCustomIndexes={handleBenchmarkCustomIndexes}
                    benchmarking={benchmarking}
                    benchmarkError={benchmarkError}
                  />
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      <ConnectionModal
        open={connModalOpen}
        onClose={() => setConnModalOpen(false)}
        apiBase={API_BASE}
        initialUrl={externalUrl}
        initialSchema={externalSchema}
        onConnected={(url, schema, catalog) => {
          setExternalUrl(url);
          setExternalSchema(schema);
          setActiveCatalog(catalog);
          setMode("external");
          setSidebarTab("schema");
          setEditorTab("query");
        }}
      />

      <AuthModal
        open={authModalOpen}
        initialMode={authModalMode}
        onClose={() => setAuthModalOpen(false)}
        apiBase={API_BASE}
        onAuthenticated={handleAuthenticated}
      />
    </div>
  );
}
