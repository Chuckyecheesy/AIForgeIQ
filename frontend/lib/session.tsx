"use client";

/**
 * The client-side session.
 *
 * Sign-in happens in the browser with the publishable key; the access token is
 * handed to `lib/api.ts`, which attaches it to every operator request. The
 * tenant and role are never taken from the client — the API resolves them from
 * the token's membership row (D-072/D-077).
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import type { Session } from "@supabase/supabase-js";

import { setAuthToken } from "./api";
import { clearActiveProductId } from "./product";
import { authConfigured, supabase } from "./supabase";

type SessionValue = {
  /** True when a provider is configured; false keeps the demo surface. */
  required: boolean;
  /** The stored session has been read (avoids a sign-in flash). */
  ready: boolean;
  signedIn: boolean;
  email: string | null;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
};

const SessionContext = createContext<SessionValue | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const client = supabase();
  const [ready, setReady] = useState(!authConfigured);
  const [signedIn, setSignedIn] = useState(false);
  const [email, setEmail] = useState<string | null>(null);

  useEffect(() => {
    if (!client) return;
    let active = true;

    const apply = (session: Session | null) => {
      if (!active) return;
      setAuthToken(session?.access_token ?? null);
      setSignedIn(Boolean(session?.access_token));
      setEmail(session?.user?.email ?? null);
      setReady(true);
    };

    void client.auth.getSession().then(({ data }) => apply(data.session));
    const { data: subscription } = client.auth.onAuthStateChange((_event, session) =>
      apply(session),
    );

    return () => {
      active = false;
      subscription.subscription.unsubscribe();
    };
  }, [client]);

  const signIn = useCallback(
    async (address: string, password: string) => {
      if (!client) throw new Error("Supabase is not configured");
      const { error } = await client.auth.signInWithPassword({ email: address, password });
      if (error) throw new Error(error.message);
      // A product picked in another tenant's session must not survive: the
      // dashboard's list re-seeds the choice for this tenant.
      clearActiveProductId();
    },
    [client],
  );

  const signOut = useCallback(async () => {
    if (!client) return;
    await client.auth.signOut();
    setAuthToken(null);
    setSignedIn(false);
    setEmail(null);
  }, [client]);

  const value = useMemo(
    () => ({
      required: Boolean(client),
      ready,
      signedIn,
      email,
      signIn,
      signOut,
    }),
    [client, ready, signedIn, email, signIn, signOut],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const value = useContext(SessionContext);
  if (value === null) {
    throw new Error("useSession must be used inside SessionProvider");
  }
  return value;
}
