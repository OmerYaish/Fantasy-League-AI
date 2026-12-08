// Small presentational pieces shared by the Rules page sections.

import Icon from "@/components/ui/Icon";

/** A collapsible rules chapter with an anchor for the section navigation. `letter` is kept for callers but not shown. */
export function RuleSection({
  id,
  title,
  summary,
  children,
}: {
  id: string;
  letter: string;
  title: string;
  summary: string;
  children: React.ReactNode;
}) {
  return (
    <details id={id} open className="group scroll-mt-24 border-t border-ink-700 first:border-t-0">
      <summary className="flex min-h-16 cursor-pointer list-none items-center gap-4 py-5 [&::-webkit-details-marker]:hidden">
        <span className="min-w-0 flex-1">
          <span className="block text-2xl font-extrabold">{title}</span>
          <span className="mt-1 block text-sm text-ink-300">{summary}</span>
        </span>
        <span className="flex h-9 w-9 items-center justify-center rounded-full border border-ink-600 text-ink-300 transition-colors group-hover:border-ink-400 group-hover:text-snow">
          <Icon name="chevron" className="h-4 w-4 transition-transform group-open:rotate-180" />
        </span>
      </summary>
      <div className="max-w-[46rem] space-y-4 pb-8 text-body leading-relaxed text-ink-200">{children}</div>
    </details>
  );
}

/** One player-facing rule statement. */
export function Rule({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="border-b border-ink-700 pb-3 last:border-b-0 last:pb-0">
      <h3 className="font-bold text-snow">{title}</h3>
      {children && <div className="mt-1.5 max-w-[68ch] space-y-1.5 text-ink-200">{children}</div>}
    </div>
  );
}

/** A worked example, collapsed by default. */
export function Example({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <details className="group/ex rounded-md bg-ink-850">
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 px-3 py-2 text-sm font-bold text-snow hover:bg-ink-800 [&::-webkit-details-marker]:hidden">
        <Icon name="plus" className="h-4 w-4 text-ink-300 transition-transform group-open/ex:rotate-45" />
        דוגמה: {title}
      </summary>
      <div className="space-y-2 px-3 pb-3 text-ink-200">{children}</div>
    </details>
  );
}

/** "שורה ........ +4" lines for a worked calculation. */
export function Calc({ rows, total }: { rows: [string, string][]; total: string }) {
  return (
    <dl className="rounded-md bg-ink-950 p-3 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-3 py-0.5">
          <dt className="text-ink-200">{label}</dt>
          <dd className="num text-base font-semibold" dir="ltr">
            {value}
          </dd>
        </div>
      ))}
      <div className="mt-1.5 flex items-center justify-between gap-3 border-t border-ink-600 pt-2 font-extrabold">
        <dt>סה״כ</dt>
        <dd className="num text-xl text-white" dir="ltr">
          {total}
        </dd>
      </div>
    </dl>
  );
}
