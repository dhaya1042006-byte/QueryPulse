"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  Copy,
  FlaskConical,
  Info,
  Loader2,
  Sparkles,
} from "lucide-react";
import type { IndexRecommendation, QueryWarning } from "@/types/analyzer";

export default function AdvisorPanel({
  recommendations,
  warnings,
  mode,
  onBenchmarkCustomIndexes,
  benchmarking,
  benchmarkError,
}: {
  recommendations: IndexRecommendation[];
  warnings: QueryWarning[];
  mode: "sandbox" | "external";
  onBenchmarkCustomIndexes: (indexSql: string) => Promise<void>;
  benchmarking: boolean;
  benchmarkError: string | null;
}) {
  const [copiedIdx, setCopiedIdx] = useState<string | null>(null);
  const [customIndexSql, setCustomIndexSql] = useState<string>("");

  useEffect(() => {
    setCustomIndexSql(
      recommendations.map((r) => r.create_sql).join("\n") ||
        "-- Write a CREATE INDEX statement to test its impact\n"
    );
  }, [recommendations]);

  const handleCopy = async (sql: string, name: string) => {
    await navigator.clipboard.writeText(sql);
    setCopiedIdx(name);
    setTimeout(() => setCopiedIdx(null), 1800);
  };

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-neutral-200 bg-neutral-50 p-4">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-black" />
          <h3 className="text-sm font-semibold text-black">
            Index Recommendations ({recommendations.length})
          </h3>
        </div>

        {recommendations.length === 0 ? (
          <p className="mt-2.5 text-xs leading-relaxed text-neutral-600">
            No missing B-tree indexes detected (either existing indexes already
            cover this access path or the query has no filter/sort predicates).
          </p>
        ) : (
          <div className="mt-3 space-y-2.5">
            {recommendations.map((rec) => (
              <div
                key={rec.index_name}
                className="rounded-lg border border-neutral-200 bg-white p-3"
              >
                <div className="flex items-start justify-between gap-2">
                  <code className="block overflow-x-auto font-mono text-xs text-black">
                    {rec.create_sql}
                  </code>
                  <button
                    type="button"
                    onClick={() => handleCopy(rec.create_sql, rec.index_name)}
                    className="inline-flex shrink-0 items-center gap-1 rounded-md border border-neutral-300 bg-neutral-50 px-2 py-1 text-[11px] text-neutral-800 hover:border-black hover:text-black"
                  >
                    {copiedIdx === rec.index_name ? (
                      <>
                        <Check className="h-3 w-3 text-black" />
                        Copied
                      </>
                    ) : (
                      <>
                        <Copy className="h-3 w-3" />
                        Copy
                      </>
                    )}
                  </button>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-neutral-600">
                  {rec.rationale}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>

      {mode === "sandbox" && (
        <div className="rounded-xl border border-neutral-200 bg-neutral-50 p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <FlaskConical className="h-4 w-4 text-black" />
              <h3 className="text-sm font-semibold text-black">
                Interactive Index Sandbox
              </h3>
            </div>
            <span className="text-[11px] text-neutral-500">
              Edit &amp; test any CREATE INDEX
            </span>
          </div>

          <textarea
            value={customIndexSql}
            onChange={(e) => setCustomIndexSql(e.target.value)}
            rows={3}
            spellCheck={false}
            placeholder="CREATE INDEX idx_custom ON orders (status, created_at DESC);"
            className="mt-3 w-full rounded-lg border border-neutral-300 bg-white p-2.5 font-mono text-xs text-black outline-none focus:border-black"
          />

          {benchmarkError && (
            <div className="mt-2 rounded-lg border border-black bg-white p-2 text-xs text-black">
              {benchmarkError}
            </div>
          )}

          <div className="mt-2.5 flex justify-end">
            <button
              type="button"
              disabled={benchmarking || !customIndexSql.trim()}
              onClick={() => onBenchmarkCustomIndexes(customIndexSql)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-black bg-black px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-neutral-800 disabled:opacity-50"
            >
              {benchmarking ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Benchmarking...
                </>
              ) : (
                <>
                  <FlaskConical className="h-3.5 w-3.5" />
                  Benchmark Custom Index
                </>
              )}
            </button>
          </div>
        </div>
      )}

      {warnings.length > 0 && (
        <div className="rounded-xl border border-neutral-200 bg-neutral-50 p-4">
          <h3 className="text-sm font-semibold text-black">
            Query Anti-Patterns &amp; Planner Notes ({warnings.length})
          </h3>
          <div className="mt-3 space-y-2.5">
            {warnings.map((w) => {
              const isWarn = w.severity === "warning";
              return (
                <div
                  key={w.title}
                  className={`rounded-lg border p-3 ${
                    isWarn
                      ? "border-black bg-white"
                      : "border-neutral-200 bg-white"
                  }`}
                >
                  <div className="flex items-center gap-2 text-xs font-semibold text-black">
                    {isWarn ? (
                      <AlertTriangle className="h-3.5 w-3.5 text-black" />
                    ) : (
                      <Info className="h-3.5 w-3.5 text-neutral-600" />
                    )}
                    <span>{w.title}</span>
                  </div>
                  <p className="mt-1 text-xs text-neutral-700">{w.detail}</p>
                  <p className="mt-1 text-xs text-neutral-600">
                    <span className="font-semibold text-black">Fix: </span>
                    {w.suggestion}
                  </p>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
