import { formatPoints, formatPrice } from "@/lib/format";

function Fact({ label, value, hint, tone = "default", wrapHint = false }: { label: string; value: string; hint?: string; tone?: "default" | "bad"; wrapHint?: boolean }) {
  return (
    <div className="min-w-0 border-s border-ink-700 ps-3 first:border-s-0 first:ps-0 sm:ps-5">
      <dt className="truncate text-xs font-semibold text-ink-300">{label}</dt>
      <dd className={`num mt-0.5 text-2xl font-extrabold leading-tight sm:text-3xl ${tone === "bad" ? "text-foul" : "text-snow"}`}>{value}</dd>
      {hint && <p className={`mt-0.5 text-xs text-ink-400 ${wrapHint ? "whitespace-normal break-words" : "hidden truncate sm:block"}`}>{hint}</p>}
    </div>
  );
}

/** Title, matchday and the three squad figures set as plain type on hairline dividers. Unknown values show "—". */
export default function TeamHeader({
  matchdayIndex,
  totalMatchdays,
  remainingBudget,
  squadCost,
  matchdayPoints,
  matchdayHint,
  totalPoints,
  totalNote,
  transfers,
}: {
  matchdayIndex: number | null;
  totalMatchdays: number | null;
  remainingBudget: number | null;
  squadCost: number;
  matchdayPoints: number | null;
  matchdayHint?: string; // what the matchday figure refers to (or why it is empty)
  totalPoints: number | null;
  totalNote?: string; // why the season total is partial, pending or provisional
  transfers: { value: string; hint: string };
}) {
  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-1">
        <h1 className="page-title">הקבוצה שלי</h1>
        <p className="mb-1 text-sm text-ink-300">
          {matchdayIndex !== null && (
            <>
              מחזור <span className="num font-bold text-snow">{matchdayIndex}</span>
              {totalMatchdays ? (
                <>
                  {" "}
                  מתוך <span className="num">{totalMatchdays}</span>
                </>
              ) : null}
              <span className="mx-2 text-ink-500">·</span>
            </>
          )}
          סה״כ <span className="num font-bold text-snow">{formatPoints(totalPoints)}</span> נק׳
          {totalNote && <span className="mt-0.5 block text-xs text-amber sm:ms-2 sm:mt-0 sm:inline">({totalNote})</span>}
        </p>
      </div>
      <dl className="grid grid-cols-3">
        <Fact
          label="תקציב פנוי"
          value={formatPrice(remainingBudget)}
          tone={remainingBudget !== null && remainingBudget < 0 ? "bad" : "default"}
          hint={remainingBudget !== null && remainingBudget < 0 ? "חריגה מהתקציב" : `עלות הקבוצה: ${formatPrice(squadCost)}`}
        />
        <Fact label="העברות" value={transfers.value} hint={transfers.hint} wrapHint />
        <Fact label="נקודות במחזור" value={formatPoints(matchdayPoints)} hint={matchdayHint} />
      </dl>
    </section>
  );
}
