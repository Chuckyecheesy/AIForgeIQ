import Link from "next/link";

import { SessionBadge } from "./SessionBadge";

/**
 * The operator nav, shared by every internal route.
 *
 * One component so a new surface cannot ship without a way back, and so the
 * buyer passport link appears only where the published `public_id` is known.
 */
const TABS = [
  { key: "workspace", href: "/", label: "Knowledge Workspace" },
  { key: "evidence", href: "/evidence", label: "Evidence Intelligence" },
  { key: "change", href: "/change", label: "Change Impact Center" },
  { key: "research", href: "/research", label: "External Research" },
] as const;

export type NavKey = (typeof TABS)[number]["key"];

export function Navigation({
  current,
  publicId,
}: {
  current: NavKey;
  publicId?: string | null;
}) {
  return (
    <nav className="flex flex-wrap gap-3 text-sm">
      {TABS.map((tab) =>
        tab.key === current ? (
          <span
            key={tab.key}
            className="rounded border border-slate-700 px-3 py-1 text-slate-200"
          >
            {tab.label}
          </span>
        ) : (
          <Link
            key={tab.key}
            className="rounded border border-slate-800 px-3 py-1 hover:border-slate-600"
            href={tab.href}
          >
            {tab.label}
          </Link>
        ),
      )}
      {publicId ? (
        <Link
          className="rounded border border-emerald-700/60 px-3 py-1 text-emerald-300 hover:border-emerald-500"
          href={`/passport?public_id=${publicId}`}
        >
          Buyer Passport
        </Link>
      ) : null}
      <span className="ml-auto">
        <SessionBadge />
      </span>
    </nav>
  );
}
