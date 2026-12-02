export default function PageShell({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-4">
      <h1 className="page-title">{title}</h1>
      <div className="sheet p-6 text-ink-200">
        <span className="stamp mb-3 text-snow">בקרוב</span>
        <p>{children}</p>
      </div>
    </section>
  );
}
