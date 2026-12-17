"use client";

import React, { useMemo } from "react";
import { AlertTriangle } from "lucide-react";
import type { PlanNodeData } from "@/types/analyzer";

function flattenNodes(
  node: PlanNodeData,
  depth = 0,
  out: Array<{ node: PlanNodeData; depth: number }> = []
) {
  out.push({ node, depth });
  for (const child of node.children) {
    flattenNodes(child, depth + 1, out);
  }
  return out;
}

export default function OperatorTable({
  root,
  onSelectNode,
  selectedNodeId,
}: {
  root: PlanNodeData;
  onSelectNode: (node: PlanNodeData) => void;
  selectedNodeId?: string;
}) {
  const rows = useMemo(() => {
    return flattenNodes(root).sort(
      (a, b) => b.node.exclusive_time_ms - a.node.exclusive_time_ms
    );
  }, [root]);

  return (
    <div className="overflow-x-auto rounded-xl border border-neutral-200 bg-white">
      <table className="w-full text-left text-xs">
        <thead className="border-b border-neutral-200 bg-neutral-50 text-[11px] uppercase tracking-wider text-neutral-500">
          <tr>
            <th className="px-3 py-2.5">Operator</th>
            <th className="px-3 py-2.5">Target</th>
            <th className="px-3 py-2.5 text-right">Excl. Time</th>
            <th className="px-3 py-2.5">Share</th>
            <th className="px-3 py-2.5 text-right">Act / Est Rows</th>
            <th className="px-3 py-2.5 text-right">Buffers</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-neutral-200 font-mono">
          {rows.map(({ node }) => {
            const selected = node.id === selectedNodeId;
            return (
              <tr
                key={node.id}
                onClick={() => onSelectNode(node)}
                className={`cursor-pointer transition hover:bg-neutral-50 ${
                  selected ? "bg-neutral-100" : ""
                }`}
              >
                <td className="px-3 py-2 font-sans font-medium text-black">
                  <div className="flex items-center gap-1.5">
                    <span
                      className={`h-2 w-2 rounded-full ${
                        node.is_bottleneck
                          ? "bg-black"
                          : "border border-neutral-400 bg-transparent"
                      }`}
                    />
                    <span>{node.node_type}</span>
                    {node.is_cardinality_mismatch && (
                      <AlertTriangle className="h-3.5 w-3.5 text-neutral-700" />
                    )}
                  </div>
                </td>
                <td className="max-w-[160px] truncate px-3 py-2 text-neutral-700">
                  {node.index_name || node.relation_name || "—"}
                </td>
                <td className="px-3 py-2 text-right font-semibold text-black">
                  {node.exclusive_time_ms.toFixed(2)} ms
                </td>
                <td className="px-3 py-2">
                  <div className="flex items-center gap-2">
                    <div className="h-1.5 w-16 overflow-hidden rounded-full bg-neutral-200">
                      <div
                        className={`h-full ${
                          node.is_bottleneck ? "bg-black" : "bg-neutral-500"
                        }`}
                        style={{ width: `${Math.min(100, node.time_percent)}%` }}
                      />
                    </div>
                    <span className="text-[11px] text-neutral-600">
                      {node.time_percent.toFixed(1)}%
                    </span>
                  </div>
                </td>
                <td className="px-3 py-2 text-right text-neutral-800">
                  {node.actual_rows.toLocaleString()}{" "}
                  <span className="text-neutral-500">
                    / {node.plan_rows.toLocaleString()}
                  </span>
                </td>
                <td className="px-3 py-2 text-right text-neutral-800">
                  {(node.shared_hit_blocks + node.shared_read_blocks).toLocaleString()}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
