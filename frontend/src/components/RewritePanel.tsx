"use client";

import React, { useState } from "react";
import { ArrowRight, Check, Copy, Play, Wand2 } from "lucide-react";
import type { QueryRewriteResult } from "@/types/analyzer";

export default function RewritePanel({
  rewrite,
  originalMs,
  onApplyRewrite,
}: {
  rewrite: QueryRewriteResult;
  originalMs: number;
  onApplyRewrite: (rewrittenSql: string, runImmediately: boolean) => void;
}) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    await navigator.clipboard.writeText(rewrite.rewritten_query);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="rounded-xl border border-black bg-neutral-50 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Wand2 className="h-4 w-4 text-black" />
          <h3 className="text-sm font-semibold text-black">
            Auto Query Rewrite ({rewrite.changes.length}{" "}
            {rewrite.changes.length === 1 ? "rule" : "rules"})
          </h3>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
          <span className="rounded border border-neutral-300 bg-white px-2 py-0.5 text-neutral-600 line-through">
            {originalMs.toFixed(2)} ms
          </span>
          {rewrite.rewritten_only_ms !== null && (
            <>
              <ArrowRight className="h-3 w-3 text-neutral-500" />
              <span className="rounded border border-neutral-400 bg-white px-2 py-0.5 text-black">
                Rewrite: {rewrite.rewritten_only_ms.toFixed(2)} ms
              </span>
            </>
          )}
          {rewrite.rewritten_with_index_ms !== null && (
            <>
              <ArrowRight className="h-3 w-3 text-neutral-500" />
              <span className="rounded border border-black bg-black px-2 py-0.5 font-semibold text-white">
                + Index: {rewrite.rewritten_with_index_ms.toFixed(2)} ms
              </span>
            </>
          )}
        </div>
      </div>

      {/* Changes Breakdown */}
      <div className="mt-3 space-y-2">
        {rewrite.changes.map((c, idx) => (
          <div
            key={`${c.rule_name}-${idx}`}
            className="rounded-lg border border-neutral-200 bg-white p-2.5 text-xs"
          >
            <div className="font-semibold text-black">{c.rule_name}</div>
            <div className="mt-1 flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
              <code className="rounded bg-neutral-100 px-1.5 py-0.5 text-neutral-600 line-through">
                {c.original_sql}
              </code>
              <ArrowRight className="h-3 w-3 text-neutral-500" />
              <code className="rounded border border-neutral-300 bg-neutral-50 px-1.5 py-0.5 font-semibold text-black">
                {c.rewritten_sql}
              </code>
            </div>
            <p className="mt-1 text-[11px] text-neutral-600">{c.reason}</p>
          </div>
        ))}
      </div>

      {/* Rewritten SQL Block */}
      <div className="mt-3 rounded-lg border border-neutral-300 bg-white p-3">
        <div className="mb-1.5 flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-neutral-500">
            Optimized Sargable SQL
          </span>
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1 rounded border border-neutral-300 bg-neutral-50 px-2 py-0.5 text-[11px] text-black hover:border-black"
          >
            {copied ? (
              <>
                <Check className="h-3 w-3" />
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
        <pre className="overflow-x-auto font-mono text-xs leading-relaxed text-black">
          {rewrite.rewritten_query}
        </pre>
      </div>

      <div className="mt-3 flex flex-wrap justify-end gap-2">
        <button
          type="button"
          onClick={() => onApplyRewrite(rewrite.rewritten_query, false)}
          className="rounded-lg border border-neutral-300 bg-white px-3 py-1.5 text-xs font-medium text-black hover:border-black"
        >
          Apply to Editor
        </button>
        <button
          type="button"
          onClick={() => onApplyRewrite(rewrite.rewritten_query, true)}
          className="inline-flex items-center gap-1.5 rounded-lg bg-black px-3 py-1.5 text-xs font-semibold text-white hover:bg-neutral-800"
        >
          <Play className="h-3 w-3 fill-current" />
          Apply &amp; Re-Profile
        </button>
      </div>
    </div>
  );
}
