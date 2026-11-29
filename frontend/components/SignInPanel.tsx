"use client";

import { useState, type FormEvent } from "react";

import { useSession } from "@/lib/session";

/**
 * Email/password sign-in for the operator surface.
 *
 * One tenant per user, so there is nothing to choose here: the membership row
 * decides the tenant and role server-side once the token is presented.
 */
export function SignInPanel() {
  const { signIn } = useSession();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(email.trim(), password);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "sign-in failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-6 py-12 text-slate-100">
      <section className="w-full max-w-sm space-y-5 rounded-lg border border-slate-800 p-6">
        <div>
          <p className="text-xs uppercase tracking-widest text-slate-500">AIForgeIQ · operator</p>
          <h1 className="mt-1 text-xl font-semibold">Sign in</h1>
          <p className="mt-2 text-sm text-slate-400">
            Your account&apos;s membership decides the manufacturer and role; the API checks both
            on every request.
          </p>
        </div>
        <form className="space-y-4" onSubmit={submit}>
          <label className="block text-sm">
            <span className="text-slate-400">Email</span>
            <input
              className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-3 py-2 text-slate-100 outline-none focus:border-sky-500"
              autoComplete="email"
              type="email"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </label>
          <label className="block text-sm">
            <span className="text-slate-400">Password</span>
            <input
              className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-3 py-2 text-slate-100 outline-none focus:border-sky-500"
              autoComplete="current-password"
              type="password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </label>
          {error ? (
            <p className="rounded-md border border-rose-500/50 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">
              {error}
            </p>
          ) : null}
          <button
            className="w-full rounded bg-sky-600 px-3 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:opacity-60"
            type="submit"
            disabled={busy}
          >
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </section>
    </main>
  );
}
