"use client";

import { useSession } from "@/lib/session";

/** Who is signed in, with the way out. Absent when no provider is configured. */
export function SessionBadge() {
  const { required, email, signOut } = useSession();
  if (!required) return null;

  return (
    <span className="flex items-center gap-3 text-xs text-slate-500">
      <span className="text-slate-300">{email ?? "signed in"}</span>
      <button
        className="rounded border border-slate-800 px-2 py-1 hover:border-slate-600"
        type="button"
        onClick={() => void signOut()}
      >
        Sign out
      </button>
    </span>
  );
}
