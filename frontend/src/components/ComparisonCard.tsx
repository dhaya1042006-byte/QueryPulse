import React from "react";
import { ArrowRight, Gauge, HardDrive, Layers } from "lucide-react";
import type { ComparisonMetrics } from "@/types/analyzer";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function ComparisonCard({
  comparison,
  medianRuns,
}: {
  comparison: ComparisonMetrics;
  medianRuns?: number;
}) {
  return (
    <div className="rounded-xl border border-neutral-300 bg-neutral-50 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span className="text-xs font-semibold uppercase tracking-wider text-neutral-500">
            Verified Sandbox Benchmark
            {medianRuns && medianRuns > 1 ? ` • Median of ${medianRuns} runs` : ""}
          </span>
          <h3 className="mt-1 text-lg font-semibold text-black">
            Before vs. After Index
          </h3>
        </div>
        <div className="flex items-center gap-2 rounded-full border border-black bg-black px-4 py-1.5 font-mono text-sm font-bold text-white">
          <Gauge className="h-4 w-4" />
          <span>{comparison.speedup_factor}x faster</span>
        </div>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-3">
        <div className="rounded-lg border border-neutral-200 bg-white p-3.5">
          <div className="text-xs text-neutral-500">Execution Time</div>
          <div className="mt-1.5 flex items-center gap-2 font-mono text-base font-semibold">
            <span className="text-neutral-400 line-through">
              {comparison.before_execution_ms.toFixed(2)} ms
            </span>
            <ArrowRight className="h-4 w-4 text-neutral-500" />
            <span className="text-black">
              {comparison.after_execution_ms.toFixed(2)} ms
            </span>
          </div>
          <div className="mt-1 text-[11px] text-neutral-500">
            {comparison.before_root_op} → {comparison.after_root_op}
          </div>
        </div>

        <div className="rounded-lg border border-neutral-200 bg-white p-3.5">
          <div className="flex items-center gap-1.5 text-xs text-neutral-500">
            <Layers className="h-3.5 w-3.5" />
            <span>8KB Pages Touched</span>
          </div>
          <div className="mt-1.5 flex items-center gap-2 font-mono text-base font-semibold">
            <span className="text-neutral-500">
              {comparison.before_buffers_total.toLocaleString()}
            </span>
            <ArrowRight className="h-4 w-4 text-neutral-500" />
            <span className="text-black">
              {comparison.after_buffers_total.toLocaleString()}
            </span>
          </div>
          <div className="mt-1 text-[11px] text-neutral-500">
            Shared buffer hits + disk reads
          </div>
        </div>

        <div className="rounded-lg border border-neutral-200 bg-white p-3.5">
          <div className="flex items-center gap-1.5 text-xs text-neutral-500">
            <HardDrive className="h-3.5 w-3.5" />
            <span>Index Storage Trade-off</span>
          </div>
          <div className="mt-1.5 font-mono text-base font-semibold text-black">
            {formatBytes(comparison.index_size_bytes)}
          </div>
          <div className="mt-1 text-[11px] text-neutral-500">
            Measured via pg_relation_size
          </div>
        </div>
      </div>
    </div>
  );
}
