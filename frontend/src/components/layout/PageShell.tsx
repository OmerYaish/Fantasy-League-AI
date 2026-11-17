export default function PageShell({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-4">
      <h1 className="text-3xl font-extrabold tracking-tight">{title}</h1>
      <div className="panel rounded-3xl p-6 text-slate-300">
        <span className="mb-3 inline-block rounded-full bg-royal-500/15 px-3 py-1 text-xs font-semibold text-royal-400">בקרוב</span>
        <p>{children}</p>
      </div>
    </section>
  );
}
