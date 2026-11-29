"use client";

import type { ReactNode } from "react";

import { SignInPanel } from "./SignInPanel";
import { useSession } from "@/lib/session";

/**
 * Gate for every operator surface.
 *
 * With no provider configured this renders its children untouched, so V0's
 * local demo keeps working. With one configured, nothing operator-facing is
 * rendered until a session exists — and even then the API, not this component,
 * is what enforces tenancy and roles.
 */
export function RequireSession({ children }: { children: ReactNode }) {
  const session = useSession();

  if (!session.required) return <>{children}</>;

  if (!session.ready) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-950 text-sm text-slate-400">
        Checking your session…
      </main>
    );
  }

  if (!session.signedIn) return <SignInPanel />;

  return <>{children}</>;
}
