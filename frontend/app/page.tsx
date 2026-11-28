import Link from "next/link";

export default function Home() {
  const experiences = [
    { route: "/", name: "Knowledge Workspace", note: "documents, uploads, versions" },
    { route: "/evidence", name: "Evidence Intelligence", note: "claims, provenance, conflicts" },
    { route: "/research", name: "External Research", note: "regulation, origin, tariff sources" },
    { route: "/change", name: "Change Impact Center", note: "agent investigations" },
    { route: "/passport/:public_id", name: "Buyer Passport", note: "public allow-listed view" },
  ];
  return (
    <main className="min-h-screen bg-slate-950 px-8 py-12 text-slate-100">
      <header className="max-w-3xl">
        <p className="text-sm uppercase tracking-widest text-slate-400">AIForgeIQ — V0 skeleton</p>
        <h1 className="mt-2 text-3xl font-semibold">
          Avonbrook Precision Works (Example) Inc. — AMB-230
        </h1>
        <p className="mt-3 text-slate-300">
          Evidence-backed Digital Product Passport workspace. Operator experiences are wired
          end-to-end in Phase 6; the backend spine (FastAPI :8000) is live at
          <span className="text-emerald-400"> /api/health</span>.
        </p>
      </header>
      <section className="mt-10 grid max-w-3xl grid-cols-1 gap-4 sm:grid-cols-2">
        {experiences.map((experience) => (
          <div key={experience.route} className="rounded-lg border border-slate-800 p-4">
            <p className="font-medium">{experience.name}</p>
            <p className="mt-1 text-sm text-slate-400">{experience.note}</p>
            <p className="mt-2 text-xs text-slate-500">{experience.route}</p>
          </div>
        ))}
      </section>
      <div className="mt-8 flex max-w-3xl flex-wrap gap-3">
        <Link
          href="/evidence"
          className="inline-block rounded border border-emerald-600/60 px-4 py-2 text-sm text-emerald-300"
        >
          Open evidence reconciliation and calculations
        </Link>
        <Link
          href="/research"
          className="inline-block rounded border border-sky-600/60 px-4 py-2 text-sm text-sky-300"
        >
          Open external web research
        </Link>
      </div>
    </main>
  );
}
