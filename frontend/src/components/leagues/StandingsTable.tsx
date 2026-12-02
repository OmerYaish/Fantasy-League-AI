import { formatPoints } from "@/lib/format";
import { positionText, type RankedEntry, type StandingEntry } from "@/lib/leagues";

const roundPoints = (entry: StandingEntry, roundId: number | null) => (roundId === null ? null : (entry.round_points[roundId] ?? null));

function YouBadge() {
  return <span className="stamp ms-2 text-snow">הקבוצה שלך</span>;
}

/**
 * Ranked rows: a table on wide screens, a compact list on phones. Points are shown as given;
 * a missing value is an em dash, never zero.
 */
export default function StandingsTable({ rows, roundId, roundLabel }: { rows: RankedEntry[]; roundId: number | null; roundLabel: string }) {
  return (
    <>
      <table className="hidden w-full border-collapse text-sm md:table">
        <caption className="sr-only">טבלת הדירוג</caption>
        <thead>
          <tr className="border-b border-ink-600 text-xs font-bold text-ink-400">
            <th scope="col" className="w-16 px-3 py-1 text-start">מקום</th>
            <th scope="col" className="px-3 py-1 text-start">קבוצה</th>
            <th scope="col" className="w-28 px-3 py-1 text-center">{roundLabel}</th>
            <th scope="col" className="w-24 px-3 py-1 text-center">סה״כ</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const you = r.entry.is_current_user;
            const cell = you ? "bg-royal-900" : "";
            return (
              <tr key={r.entry.team_id} aria-current={you ? "true" : undefined} className="border-b border-ink-700">
                <td className={`num px-3 py-2.5 text-xl font-extrabold ${cell}`}>
                  <span dir="ltr">{positionText(r)}</span>
                </td>
                <td className={`px-3 py-2.5 ${cell}`}>
                  <span className="font-semibold">{r.entry.team_name}</span>
                  {you && <YouBadge />}
                  {r.entry.manager_name && <span className="block text-xs text-ink-300">{r.entry.manager_name}</span>}
                </td>
                <td className={`num px-3 py-2.5 text-center text-lg ${cell}`}>{formatPoints(roundPoints(r.entry, roundId))}</td>
                <td className={`num px-3 py-2.5 text-center text-xl font-extrabold ${cell}`}>{formatPoints(r.entry.total_points)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>

      <ol className="divide-y divide-ink-700 border-y border-ink-700 md:hidden" aria-label="טבלת הדירוג">
        {rows.map((r) => {
          const you = r.entry.is_current_user;
          return (
            <li
              key={r.entry.team_id}
              aria-current={you ? "true" : undefined}
              className={`flex min-h-14 items-center gap-3 px-2 py-2 ${you ? "bg-royal-900" : ""}`}
            >
              <span dir="ltr" className="num flex h-9 w-9 shrink-0 items-center justify-center text-xl font-extrabold">
                {positionText(r)}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-semibold">
                  {r.entry.team_name}
                  {you && <YouBadge />}
                </span>
                {r.entry.manager_name && <span className="block truncate text-xs text-ink-300">{r.entry.manager_name}</span>}
              </span>
              <span className="text-center">
                <span className="block text-2xs text-ink-400">{roundLabel}</span>
                <span className="num block text-base">{formatPoints(roundPoints(r.entry, roundId))}</span>
              </span>
              <span className="text-center">
                <span className="block text-2xs text-ink-400">סה״כ</span>
                <span className="num block text-xl font-extrabold">{formatPoints(r.entry.total_points)}</span>
              </span>
            </li>
          );
        })}
      </ol>
    </>
  );
}
