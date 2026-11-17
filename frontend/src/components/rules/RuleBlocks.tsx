// Small presentational pieces shared by the Rules page sections.

export type RuleStatus = "verified" | "approved" | "confirm" | "planned";

const STATUS: Record<RuleStatus, { label: string; className: string }> = {
  verified: { label: "מאומת", className: "bg-accent/15 text-accent" },
  approved: { label: "החלטה מאושרת", className: "bg-royal-500/20 text-royal-400" },
  confirm: { label: "טעון אישור", className: "bg-amber-400/15 text-amber-200" },
  planned: { label: "מתוכנן", className: "bg-white/10 text-slate-300" },
};

export function StatusBadge({ status }: { status: RuleStatus }) {
  return <span className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-bold ${STATUS[status].className}`}>{STATUS[status].label}</span>;
}

export const STATUS_LEGEND: { status: RuleStatus; text: string }[] = [
  { status: "verified", text: "נבדק מול נתוני העונה או מנוע הניקוד" },
  { status: "approved", text: "כלל מוצר שאושר ומיושם באפליקציה" },
  { status: "confirm", text: "טרם הוגדר או לא אומת — דורש החלטה" },
  { status: "planned", text: "יכולת עתידית שטרם מומשה" },
];

/** A collapsible rules section with an anchor for the section navigation. */
export function RuleSection({
  id,
  letter,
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
    <details id={id} open className="panel group scroll-mt-24 overflow-hidden rounded-3xl">
      <summary className="flex cursor-pointer list-none items-center gap-3 p-4 hover:bg-white/[0.03] focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-royal-400 sm:p-5 [&::-webkit-details-marker]:hidden">
        <span aria-hidden className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-b from-royal-500 to-royal-600 text-lg font-extrabold text-white shadow-lg shadow-royal-600/30">
          {letter}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block text-lg font-extrabold sm:text-xl">{title}</span>
          <span className="block text-xs text-slate-400 sm:text-sm">{summary}</span>
        </span>
        <svg viewBox="0 0 20 20" aria-hidden className="h-5 w-5 shrink-0 text-slate-400 transition-transform group-open:rotate-180">
          <path d="M5 7.5 10 12.5 15 7.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </summary>
      <div className="space-y-4 border-t border-white/10 p-4 text-sm leading-relaxed text-slate-200 sm:p-5">{children}</div>
    </details>
  );
}

/** One rule statement with its status. */
export function Rule({ status, title, children }: { status: RuleStatus; title: string; children?: React.ReactNode }) {
  return (
    <div className="rounded-2xl bg-white/[0.03] p-3 ring-1 ring-white/10">
      <div className="flex items-start justify-between gap-2">
        <h3 className="font-bold text-white">{title}</h3>
        <StatusBadge status={status} />
      </div>
      {children && <div className="mt-1.5 space-y-1.5 text-slate-300">{children}</div>}
    </div>
  );
}

/** A worked example, collapsed by default. */
export function Example({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <details className="group/ex rounded-2xl bg-royal-500/[0.07] ring-1 ring-royal-400/20">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2.5 text-sm font-semibold text-royal-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-royal-400 [&::-webkit-details-marker]:hidden">
        <span aria-hidden className="text-base leading-none transition-transform group-open/ex:rotate-45">+</span>
        דוגמה: {title}
      </summary>
      <div className="space-y-1.5 px-3 pb-3 text-slate-200">{children}</div>
    </details>
  );
}

/** "שורה ........ +4" lines for a worked calculation. */
export function Calc({ rows, total }: { rows: [string, string][]; total: string }) {
  return (
    <dl className="rounded-xl bg-navy-950/60 p-2.5 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-3 py-0.5">
          <dt className="text-slate-300">{label}</dt>
          <dd className="tabular-nums font-semibold" dir="ltr">{value}</dd>
        </div>
      ))}
      <div className="mt-1 flex justify-between gap-3 border-t border-white/10 pt-1.5 font-extrabold">
        <dt>סה״כ</dt>
        <dd className="tabular-nums" dir="ltr">{total}</dd>
      </div>
    </dl>
  );
}
