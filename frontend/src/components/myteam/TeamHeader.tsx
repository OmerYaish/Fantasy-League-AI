import { formatPoints, formatPrice } from "@/lib/format";

function Stat({ label, value, hint, highlight = false }: { label: string; value: string; hint?: string; highlight?: boolean }) {
  return (
    <div className={`rounded-2xl px-4 py-3 ${highlight ? "bg-royal-500/15 ring-1 ring-royal-400/30" : "bg-white/[0.04] ring-1 ring-white/10"}`}>
      <dt className="text-xs font-medium text-slate-400">{label}</dt>
      <dd className={`mt-0.5 text-2xl font-extrabold tabular-nums ${highlight ? "text-white" : ""}`}>{value}</dd>
      {hint && <p className="mt-0.5 text-[11px] text-slate-500">{hint}</p>}
    </div>
  );
}

/** Title, matchday and squad figures. Values the app cannot know yet are shown as "—" with a reason. */
export default function TeamHeader({
  matchdayIndex,
  totalMatchdays,
  remainingBudget,
  squadCost,
  matchdayPoints,
  totalPoints,
  transfers,
}: {
  matchdayIndex: number | null;
  totalMatchdays: number | null;
  remainingBudget: number | null;
  squadCost: number;
  matchdayPoints: number | null;
  totalPoints: number | null;
  transfers: { value: string; hint: string };
}) {
  return (
    <section className="panel relative overflow-hidden rounded-3xl p-4 sm:p-6">
      <div aria-hidden className="pointer-events-none absolute -top-24 -start-24 h-64 w-64 rounded-full bg-royal-500/25 blur-3xl" />
      <div className="relative flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-sm font-semibold text-royal-400">ליגת האלופות · פנטזי</p>
          <h1 className="text-3xl font-extrabold tracking-tight sm:text-4xl">הקבוצה שלי</h1>
        </div>
        {matchdayIndex !== null && (
          <div className="rounded-2xl bg-white/5 px-4 py-2 text-center ring-1 ring-white/10">
            <p className="text-[11px] text-slate-400">מחזור נוכחי</p>
            <p className="text-lg font-extrabold">
              <span className="num">{matchdayIndex}</span>
              {totalMatchdays ? <span className="text-sm font-medium text-slate-400"> / <span className="num">{totalMatchdays}</span></span> : null}
            </p>
          </div>
        )}
      </div>
      <dl className="relative mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4 sm:gap-3">
        <Stat label="נקודות במחזור" value={formatPoints(matchdayPoints)} hint={matchdayPoints === null ? "אין קבוצה שמורה" : undefined} highlight />
        <Stat label="סה״כ נקודות" value={formatPoints(totalPoints)} hint={totalPoints === null ? "אין קבוצה שמורה" : undefined} />
        <Stat
          label="תקציב פנוי"
          value={formatPrice(remainingBudget)}
          hint={remainingBudget !== null && remainingBudget < 0 ? "חריגה מהתקציב" : `עלות הקבוצה: ${formatPrice(squadCost)}`}
        />
        <Stat label="העברות" value={transfers.value} hint={transfers.hint} />
      </dl>
    </section>
  );
}
