/**
 * Which build this page is running, and which build the edge is serving now.
 *
 * A deploy writes new content-hashed chunks and a new HTML page, but an open tab
 * keeps the JavaScript it loaded. That tab then requests chunks that no longer
 * exist, or calls a newer API with older code — and it looks like the site is
 * broken rather than stale. `scripts/build_frontend.sh` writes `/version.json`
 * with the commit it built, and inlines the same commit as
 * `NEXT_PUBLIC_BUILD_SHA`; comparing the two is what turns that into a reload.
 */

/** The commit baked into this bundle at build time; `"local"` under `next dev`. */
export const loadedBuild = process.env.NEXT_PUBLIC_BUILD_SHA ?? "local";

/** True only when both sides are known and they disagree. */
export function needsReload(loaded: string, deployed: string | null): boolean {
  if (!deployed || deployed === "local" || loaded === "local") return false;
  return deployed !== loaded;
}

/** The build `/version.json` reports right now, or null if it cannot be read. */
export async function deployedBuild(): Promise<string | null> {
  try {
    const response = await fetch(`/version.json?ts=${Date.now()}`, {
      cache: "no-store",
    });
    if (!response.ok) return null;
    const body = (await response.json()) as { build?: unknown };
    return typeof body.build === "string" ? body.build : null;
  } catch {
    return null;
  }
}
