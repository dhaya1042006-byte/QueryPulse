"use client";

import React, { useState } from "react";
import { Database, Loader2, Plug, X } from "lucide-react";
import type { SchemaCatalog } from "@/types/analyzer";

export default function ConnectionModal({
  open,
  onClose,
  apiBase,
  initialUrl,
  initialSchema,
  onConnected,
}: {
  open: boolean;
  onClose: () => void;
  apiBase: string;
  initialUrl: string;
  initialSchema: string;
  onConnected: (url: string, schema: string, catalog: SchemaCatalog) => void;
}) {
  const [url, setUrl] = useState(initialUrl);
  const [schema, setSchema] = useState(initialSchema || "public");
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const handleConnect = async (e: React.FormEvent) => {
    e.preventDefault();
    setTesting(true);
    setError(null);
    try {
      const res = await fetch(`${apiBase}/api/connections/introspect`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ connection_url: url, schema_name: schema }),
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error(body.detail || "Failed to introspect database.");
      }
      onConnected(url, schema, body as SchemaCatalog);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Connection failed.");
    } finally {
      setTesting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm">
      <div className="w-full max-w-lg rounded-2xl border border-neutral-300 bg-white p-6 shadow-2xl">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Plug className="h-5 w-5 text-black" />
            <h2 className="text-lg font-semibold text-black">
              Connect PostgreSQL Database
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-neutral-500 hover:bg-neutral-100 hover:text-black"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="mt-2 text-xs leading-relaxed text-neutral-600">
          Connect any local or cloud PostgreSQL database (Neon, Supabase, RDS).
          Queries run strictly inside{" "}
          <code className="font-semibold text-black">BEGIN READ ONLY</code> with a 3s
          timeout, and credentials are never stored on disk.
        </p>

        <form onSubmit={handleConnect} className="mt-4 space-y-4">
          <div>
            <label className="block text-xs font-medium text-neutral-800">
              PostgreSQL Connection URI
            </label>
            <input
              type="password"
              required
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="postgresql://user:password@host:5432/dbname?sslmode=require"
              className="mt-1.5 w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 font-mono text-xs text-black outline-none focus:border-black"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-neutral-800">
              Target Schema
            </label>
            <input
              type="text"
              required
              value={schema}
              onChange={(e) => setSchema(e.target.value)}
              placeholder="public"
              className="mt-1.5 w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 font-mono text-xs text-black outline-none focus:border-black"
            />
          </div>

          {error && (
            <div className="rounded-lg border border-black bg-neutral-100 p-3 text-xs text-black">
              {error}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-neutral-300 px-3.5 py-2 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={testing}
              className="inline-flex items-center gap-1.5 rounded-lg bg-black px-4 py-2 text-xs font-semibold text-white hover:bg-neutral-800 disabled:opacity-60"
            >
              {testing ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Introspecting...
                </>
              ) : (
                <>
                  <Database className="h-3.5 w-3.5" />
                  Connect &amp; Load Schema
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
