import { formatPoints } from "@/lib/format";
import { positionText, type RankedEntry, type StandingEntry } from "@/lib/leagues";

const roundPoints = (entry: StandingEntry, roundId: number | null) => (roundId === null ? null : (entry.round_points[roundId] ?? null));

function YouBadge() {
  return <span className="ms-1.5 rounded bg-royal-500 px-1.5 py-px text-[10px] font-bold text-white">הקבוצה שלך</span>;
}

/**
 * Ranked rows: a table on wide screens, a compact list on phones. Points are shown as given;
 * a missing value is an em dash, never zero.
 */
export default function StandingsTable({ rows, roundId, roundLabel }: { rows: RankedEntry[]; roundId: number | null; roundLabel: string }) {
  return (
    <>
      <table className="hidden w-full border-separate border-spacing-y-1 text-sm md:table">
        <caption className="sr-only">טבלת הדירוג</caption>
        <thead>
          <tr className="text-[11px] font-semibold text-slate-400">
            <th scope="col" className="w-16 px-3 py-1 text-start">מקום</th>
            <th scope="col" className="px-3 py-1 text-start">קבוצה</th>
            <th scope="col" className="w-28 px-3 py-1 text-center">{roundLabel}</th>
            <th scope="col" className="w-24 px-3 py-1 text-center">סה״כ</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const you = r.entry.is_current_user;
            const cell = you ? "bg-royal-500/20" : "bg-white/[0.04]";
            return (
              <tr key={r.entry.team_id} aria-current={you ? "true" : undefined}>
                <td className={`rounded-s-xl px-3 py-2.5 font-extrabold tabular-nums ${cell}`}>
                  <span dir="ltr">{positionText(r)}</span>
                </td>
                <td className={`px-3 py-2.5 ${cell}`}>
                  <span className="font-semibold">{r.entry.team_name}</span>
                  {you && <YouBadge />}
                  {r.entry.manager_name && <span className="block text-xs text-slate-400">{r.entry.manager_name}</span>}
                </td>
                <td className={`px-3 py-2.5 text-center tabular-nums ${cell}`}>{formatPoints(roundPoints(r.entry, roundId))}</td>
                <td className={`rounded-e-xl px-3 py-2.5 text-center font-bold tabular-nums ${cell}`}>{formatPoints(r.entry.total_points)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>

      <ol className="space-y-1.5 md:hidden" aria-label="טבלת הדירוג">
        {rows.map((r) => {
          const you = r.entry.is_current_user;
          return (
            <li
              key={r.entry.team_id}
              aria-current={you ? "true" : undefined}
              className={`flex items-center gap-3 rounded-2xl p-2.5 ring-1 ${you ? "bg-royal-500/20 ring-royal-400/40" : "bg-white/[0.04] ring-white/10"}`}
            >
              <span dir="ltr" className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-navy-950/70 text-sm font-extrabold tabular-nums">
                {positionText(r)}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-semibold">
                  {r.entry.team_name}
                  {you && <YouBadge />}
                </span>
                {r.entry.manager_name && <span className="block truncate text-xs text-slate-400">{r.entry.manager_name}</span>}
              </span>
              <span className="text-center">
                <span className="block text-[10px] text-slate-400">{roundLabel}</span>
                <span className="block text-sm tabular-nums">{formatPoints(roundPoints(r.entry, roundId))}</span>
              </span>
              <span className="text-center">
                <span className="block text-[10px] text-slate-400">סה״כ</span>
                <span className="block text-base font-extrabold tabular-nums">{formatPoints(r.entry.total_points)}</span>
              </span>
            </li>
          );
        })}
      </ol>
    </>
  );
}
