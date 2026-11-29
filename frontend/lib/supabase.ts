/**
 * The browser's Supabase client, used for sign-in only.
 *
 * The publishable key is public by design and the browser never queries the
 * database with it: the API verifies the access token against the project's
 * JWKS and resolves the tenant from `memberships` (D-072/D-077). When the two
 * variables are absent the frontend keeps V0's demo surface — no provider, no
 * network, one seeded tenant.
 */

"use client";

import { createClient, type SupabaseClient } from "@supabase/supabase-js";

const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
const publishableKey = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;

/** True when a deploy configured an identity provider. */
export const authConfigured = Boolean(url && publishableKey);

let client: SupabaseClient | null = null;

export function supabase(): SupabaseClient | null {
  if (!authConfigured) return null;
  client ??= createClient(url as string, publishableKey as string, {
    auth: {
      persistSession: true,
      autoRefreshToken: true,
      detectSessionInUrl: true,
      flowType: "pkce",
    },
  });
  return client;
}
