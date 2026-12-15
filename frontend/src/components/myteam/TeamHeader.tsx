import { formatPoints, formatPrice } from "@/lib/format";
import { savedTeamName } from "@/lib/teamName";

// Hairline dividers between figures: two per row on phones (budget, transfers / matchday points, season total),
// one row of four from `sm`. The first figure of each row has no divider.
const CELL =
  "min-w-0 border-s border-ink-700 ps-3 sm:ps-5 [&:nth-child(odd)]:border-s-0 [&:nth-child(odd)]:ps-0 " +
  "sm:[&:nth-child(odd)]:border-s sm:[&:nth-child(odd)]:ps-5 sm:first:border-s-0 sm:first:ps-0";

function Fact({ label, value, hint, tone = "default", wrapHint = false, hintTone = "default" }: { label: string; value: string; hint?: string; tone?: "default" | "bad"; wrapHint?: boolean; hintTone?: "default" | "warn" }) {
  return (
    <div className={CELL}>
      <dt className="truncate text-xs font-semibold text-ink-300">{label}</dt>
      <dd className={`num mt-0.5 text-2xl font-extrabold leading-tight sm:text-3xl ${tone === "bad" ? "text-foul" : "text-snow"}`}>{value}</dd>
      {hint && <p className={`mt-0.5 text-xs ${hintTone === "warn" ? "text-amber" : "text-ink-400"} ${wrapHint ? "whitespace-normal break-words" : "hidden truncate sm:block"}`}>{hint}</p>}
    </div>
  );
}

/**
 * Title, matchday and the four figures set as plain type on hairline dividers. The two scoring figures, the
 * matchday's points and the season total, are the same component, so they share size, weight and alignment.
 * Unknown values show "—".
 */
export default function TeamHeader({
  name,
  matchdayIndex,
  totalMatchdays,
  remainingBudget,
  squadCost,
  matchdayPoints,
  matchdayHint,
  totalPoints,
  totalNote,
  totalHint,
  transfers,
}: {
  name?: string | null;
  matchdayIndex: number | null;
  totalMatchdays: number | null;
  remainingBudget: number | null;
  squadCost: number;
  matchdayPoints: number | null;
  matchdayHint?: string; // what the matchday figure refers to (or why it is empty)
  totalPoints: number | null;
  totalNote?: string; // why the season total is partial or pending (shown in place of totalHint, always visible)
  totalHint?: string; // what the season total covers
  transfers: { value: string; hint: string };
}) {
  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-1">
        <h1 className="page-title min-w-0 break-words [overflow-wrap:anywhere]">{savedTeamName(name) ?? "הקבוצה שלי"}</h1>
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
            </>
          )}
        </p>
      </div>
      <dl className="grid grid-cols-2 gap-y-4 sm:grid-cols-4">
        <Fact
          label="תקציב פנוי"
          value={formatPrice(remainingBudget)}
          tone={remainingBudget !== null && remainingBudget < 0 ? "bad" : "default"}
          hint={remainingBudget !== null && remainingBudget < 0 ? "חריגה מהתקציב" : `עלות הקבוצה: ${formatPrice(squadCost)}`}
        />
        <Fact label="העברות" value={transfers.value} hint={transfers.hint} wrapHint />
        <Fact label="נקודות במחזור" value={formatPoints(matchdayPoints)} hint={matchdayHint} />
        <Fact
          label="סה״כ נקודות"
          value={formatPoints(totalPoints)}
          hint={totalNote ?? totalHint}
          wrapHint={Boolean(totalNote)}
          hintTone={totalNote ? "warn" : "default"}
        />
      </dl>
    </section>
  );
}
