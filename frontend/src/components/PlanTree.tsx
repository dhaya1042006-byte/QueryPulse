"use client";

import React, { useMemo } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  Handle,
  Position,
  type Node,
  type Edge,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { AlertTriangle, Clock, Database, Layers } from "lucide-react";
import type { PlanNodeData } from "@/types/analyzer";

type PlanFlowData = {
  planNode: PlanNodeData;
  selected: boolean;
};

type PlanFlowNode = Node<PlanFlowData, "planNode">;

function PlanNodeCard({ data }: NodeProps<PlanFlowNode>) {
  const n = data.planNode;
  const isFast = n.node_type.includes("Index") && !n.is_bottleneck;

  const borderClass = data.selected
    ? "border-2 border-black bg-neutral-100 ring-2 ring-black/25"
    : n.is_bottleneck
      ? "border-2 border-black bg-neutral-50"
      : isFast
        ? "border border-neutral-500 bg-white"
        : "border border-neutral-300 bg-white";

  const badgeClass = n.is_bottleneck
    ? "bg-black text-white border-black"
    : isFast
      ? "bg-neutral-200 text-black border-neutral-400"
      : "bg-neutral-100 text-neutral-700 border-neutral-300";

  return (
    <div
      className={`w-[270px] cursor-pointer rounded-xl p-3 shadow-sm transition-all ${borderClass}`}
    >
      <Handle
        type="target"
        position={Position.Top}
        className="!h-2.5 !w-2.5 !border-neutral-400 !bg-black"
      />

      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-sm font-semibold text-black">{n.node_type}</div>
          {(n.relation_name || n.index_name) && (
            <div className="mt-0.5 flex items-center gap-1 text-xs text-neutral-600">
              <Database className="h-3 w-3 shrink-0" />
              <span className="truncate">
                {n.index_name ? `${n.index_name}` : n.relation_name}
                {n.relation_name && n.index_name ? ` on ${n.relation_name}` : ""}
              </span>
            </div>
          )}
        </div>
        <span
          className={`shrink-0 rounded-md border px-1.5 py-0.5 font-mono text-[11px] font-semibold ${badgeClass}`}
        >
          {n.time_percent.toFixed(1)}%
        </span>
      </div>

      <div className="mt-2.5 grid grid-cols-2 gap-1.5 rounded-lg border border-neutral-200 bg-neutral-50 p-2 font-mono text-[11px]">
        <div className="flex items-center gap-1 text-neutral-800">
          <Clock className="h-3 w-3 text-neutral-500" />
          <span>{n.exclusive_time_ms.toFixed(2)} ms</span>
        </div>
        <div className="flex items-center gap-1 text-neutral-800">
          <Layers className="h-3 w-3 text-neutral-500" />
          <span>
            {(n.shared_hit_blocks + n.shared_read_blocks).toLocaleString()} blk
          </span>
        </div>
        <div className="col-span-2 text-neutral-600">
          Rows:{" "}
          <span className="font-semibold text-black">
            {n.actual_rows.toLocaleString()}
          </span>{" "}
          <span className="text-neutral-500">
            (est {n.plan_rows.toLocaleString()})
          </span>
          {n.actual_loops > 1 && (
            <span className="ml-1 font-semibold text-black">×{n.actual_loops}</span>
          )}
        </div>
      </div>

      {(n.filter || n.index_cond || n.sort_key.length > 0) && (
        <div className="mt-2 truncate rounded border border-neutral-200 bg-neutral-50 px-2 py-1 font-mono text-[10px] text-neutral-700">
          {n.index_cond || n.filter || `Sort: ${n.sort_key.join(", ")}`}
        </div>
      )}

      {n.is_cardinality_mismatch && (
        <div className="mt-2 flex items-center gap-1 rounded border border-neutral-400 bg-neutral-100 px-2 py-0.5 text-[10px] font-medium text-black">
          <AlertTriangle className="h-3 w-3 shrink-0" />
          <span>10x+ row estimate mismatch</span>
        </div>
      )}

      <Handle
        type="source"
        position={Position.Bottom}
        className="!h-2.5 !w-2.5 !border-neutral-400 !bg-black"
      />
    </div>
  );
}

const nodeTypes = { planNode: PlanNodeCard };

function layoutTree(
  root: PlanNodeData,
  selectedNodeId?: string
): { nodes: PlanFlowNode[]; edges: Edge[]; byId: Record<string, PlanNodeData> } {
  const nodes: PlanFlowNode[] = [];
  const edges: Edge[] = [];
  const byId: Record<string, PlanNodeData> = {};
  const X_SPACING = 310;
  const Y_SPACING = 200;

  let leafCounter = 0;

  function place(node: PlanNodeData, depth: number): number {
    byId[node.id] = node;
    let xPos: number;
    if (node.children.length === 0) {
      xPos = leafCounter * X_SPACING;
      leafCounter += 1;
    } else {
      const childXs = node.children.map((child) => {
        const cx = place(child, depth + 1);
        edges.push({
          id: `${node.id}->${child.id}`,
          source: node.id,
          target: child.id,
          animated: child.is_bottleneck,
          style: {
            stroke: child.is_bottleneck ? "#000000" : "#a3a3a3",
            strokeWidth: child.is_bottleneck ? 2.5 : 1.5,
          },
        });
        return cx;
      });
      xPos = (Math.min(...childXs) + Math.max(...childXs)) / 2;
    }

    nodes.push({
      id: node.id,
      type: "planNode",
      position: { x: xPos, y: depth * Y_SPACING },
      data: { planNode: node, selected: node.id === selectedNodeId },
    });

    return xPos;
  }

  place(root, 0);
  return { nodes, edges, byId };
}

export default function PlanTree({
  root,
  selectedNodeId,
  onSelectNode,
}: {
  root: PlanNodeData;
  selectedNodeId?: string;
  onSelectNode?: (node: PlanNodeData) => void;
}) {
  const { nodes, edges, byId } = useMemo(
    () => layoutTree(root, selectedNodeId),
    [root, selectedNodeId]
  );

  return (
    <div className="h-[460px] w-full overflow-hidden rounded-xl border border-neutral-200 bg-neutral-50">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodeClick={(_evt, node) => {
          const found = byId[node.id];
          if (found && onSelectNode) onSelectNode(found);
        }}
        fitView
        fitViewOptions={{ padding: 0.2 }}
        proOptions={{ hideAttribution: true }}
      >
        <Background color="#e5e5e5" gap={20} />
        <Controls className="!border-neutral-300 !bg-white !text-black" />
      </ReactFlow>
    </div>
  );
}
