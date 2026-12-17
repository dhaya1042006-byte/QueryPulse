"use client";

import React, { useEffect, useState } from "react";
import { Eye, EyeOff, Loader2, LogIn, UserPlus, X } from "lucide-react";
import type { AuthResponse } from "@/types/analyzer";

export default function AuthModal({
  open,
  initialMode,
  onClose,
  apiBase,
  onAuthenticated,
}: {
  open: boolean;
  initialMode: "login" | "register";
  onClose: () => void;
  apiBase: string;
  onAuthenticated: (auth: AuthResponse) => void;
}) {
  const [tab, setTab] = useState<"login" | "register">(initialMode);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setTab(initialMode);
    setError(null);
  }, [initialMode, open]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const endpoint =
        tab === "login" ? "/api/auth/login" : "/api/auth/register";
      const payload =
        tab === "login" ? { email, password } : { name, email, password };

      const res = await fetch(`${apiBase}${endpoint}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error(body.detail || "Authentication failed.");
      }
      onAuthenticated(body as AuthResponse);
      setPassword("");
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm">
      <div className="w-full max-w-md rounded-2xl border border-neutral-300 bg-white p-6 shadow-2xl">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold text-black">
            {tab === "login" ? "Sign in to QueryPulse" : "Create an Account"}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-neutral-500 hover:bg-neutral-100 hover:text-black"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 grid grid-cols-2 rounded-lg border border-neutral-300 bg-neutral-100 p-0.5 text-xs font-medium">
          <button
            type="button"
            onClick={() => {
              setTab("login");
              setError(null);
            }}
            className={`rounded-md py-1.5 transition ${
              tab === "login"
                ? "bg-black text-white"
                : "text-neutral-600 hover:text-black"
            }`}
          >
            Sign In
          </button>
          <button
            type="button"
            onClick={() => {
              setTab("register");
              setError(null);
            }}
            className={`rounded-md py-1.5 transition ${
              tab === "register"
                ? "bg-black text-white"
                : "text-neutral-600 hover:text-black"
            }`}
          >
            Create Account
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-3.5">
          {tab === "register" && (
            <div>
              <label className="block text-xs font-medium text-neutral-800">
                Full Name
              </label>
              <input
                type="text"
                required
                minLength={2}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Jane Doe"
                className="mt-1 w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-xs text-black outline-none focus:border-black"
              />
            </div>
          )}

          <div>
            <label className="block text-xs font-medium text-neutral-800">
              Email Address
            </label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@company.com"
              className="mt-1 w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-xs text-black outline-none focus:border-black"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-neutral-800">
              Password
            </label>
            <div className="relative mt-1">
              <input
                type={showPassword ? "text" : "password"}
                required
                minLength={tab === "register" ? 6 : 1}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={
                  tab === "register" ? "At least 6 characters" : "Enter password"
                }
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 pr-9 text-xs text-black outline-none focus:border-black"
              />
              <button
                type="button"
                onClick={() => setShowPassword((v) => !v)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-neutral-500 hover:text-black"
                aria-label="Toggle password visibility"
              >
                {showPassword ? (
                  <EyeOff className="h-3.5 w-3.5" />
                ) : (
                  <Eye className="h-3.5 w-3.5" />
                )}
              </button>
            </div>
          </div>

          {error && (
            <div className="rounded-lg border border-black bg-neutral-100 p-2.5 text-xs text-black">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="mt-2 inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-black px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-neutral-800 disabled:opacity-60"
          >
            {submitting ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                {tab === "login" ? "Signing in..." : "Creating account..."}
              </>
            ) : tab === "login" ? (
              <>
                <LogIn className="h-3.5 w-3.5" />
                Sign In
              </>
            ) : (
              <>
                <UserPlus className="h-3.5 w-3.5" />
                Create Account
              </>
            )}
          </button>
        </form>

        <p className="mt-3 text-center text-[11px] text-neutral-500">
          Your saved query profiles and benchmarks are scoped to your account.
        </p>
      </div>
    </div>
  );
}
