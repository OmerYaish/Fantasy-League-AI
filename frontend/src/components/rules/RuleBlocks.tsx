// Small presentational pieces shared by the Rules page sections.

import Icon from "@/components/ui/Icon";

export type RuleStatus = "verified" | "approved" | "confirm" | "planned";

const STATUS: Record<RuleStatus, { label: string; className: string }> = {
  verified: { label: "מאומת", className: "text-pass" },
  approved: { label: "החלטה מאושרת", className: "text-spark" },
  confirm: { label: "טעון אישור", className: "text-amber" },
  planned: { label: "מתוכנן", className: "text-ink-300" },
};

/** Rule status, stamped onto the rule. */
export function StatusBadge({ status }: { status: RuleStatus }) {
  return <span className={`stamp shrink-0 ${STATUS[status].className}`}>{STATUS[status].label}</span>;
}

export const STATUS_LEGEND: { status: RuleStatus; text: string }[] = [
  { status: "verified", text: "נבדק מול נתוני העונה או מנוע הניקוד" },
  { status: "approved", text: "כלל מוצר שאושר ומיושם באפליקציה" },
  { status: "confirm", text: "טרם הוגדר או לא אומת — דורש החלטה" },
  { status: "planned", text: "יכולת עתידית שטרם מומשה" },
];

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

/** One rule statement with its status. */
export function Rule({ status, title, children }: { status: RuleStatus; title: string; children?: React.ReactNode }) {
  return (
    <div className="border-b border-ink-700 pb-3 last:border-b-0 last:pb-0">
      <div className="flex items-start justify-between gap-3">
        <h3 className="font-bold text-snow">{title}</h3>
        <StatusBadge status={status} />
      </div>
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
