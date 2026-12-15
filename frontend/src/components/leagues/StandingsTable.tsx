import { formatPoints } from "@/lib/format";
import { standingView } from "@/lib/leagueStandings";
import type { LeagueMember, LeagueStanding } from "@/lib/leaguesSource";

export interface StandingMemberActions {
  members: LeagueMember[];
  busy: boolean;
  onRemove: (member: LeagueMember) => void;
}

function MemberAction({ entry, actions }: { entry: LeagueStanding; actions: StandingMemberActions | undefined }) {
  const member = actions?.members.find((member) => member.member_id === entry.member_id);
  if (!actions || !member || member.is_admin) return null;
  return (
    <button type="button" className="btn btn-ghost shrink-0 text-sm" disabled={actions.busy}
      aria-label={`הסרת ${member.team_name ?? member.manager_name ?? "משתתף"}`} onClick={() => actions.onRemove(member)}>הסרה</button>
  );
}

function TeamName({ entry, roundId, onViewSquad }: {
  entry: LeagueStanding; roundId: number | null; onViewSquad?: (entry: LeagueStanding) => void;
}) {
  const round = entry.rounds.find((r) => r.round_id === roundId);
  const viewable = onViewSquad && round && ["scored", "in_progress", "awaiting_score", "incomplete"].includes(round.state);
  return (
    <>
      {viewable ? (
        <button type="button" className="min-h-11 w-full break-words text-start font-bold text-spark-hi underline decoration-royal-500 underline-offset-4 [overflow-wrap:anywhere]"
          aria-label={`צפייה בהרכב של ${entry.team_name ?? "קבוצה ללא שם"}`} onClick={() => onViewSquad(entry)}>
          {entry.team_name ?? "קבוצה ללא שם"}
        </button>
      ) : <span className="block break-words font-bold [overflow-wrap:anywhere]">{entry.team_name ?? "קבוצה ללא שם"}</span>}
      <span className="block break-words text-xs text-ink-300 [overflow-wrap:anywhere]">{entry.manager_name ?? "שם המנהל אינו זמין"}</span>
      {entry.is_current_user && <span className="stamp mt-1 text-snow">הקבוצה שלך</span>}
    </>
  );
}

function Score({ entry, roundId }: { entry: LeagueStanding; roundId: number | null }) {
  const view = standingView(entry, roundId);
  return (
    <span className={view.partial ? "text-amber" : ""}>
      <span dir="ltr" className="num block text-xl font-extrabold">{formatPoints(view.value)}</span>
      {view.partial && <span className="block text-xs">סכום חלקי</span>}
    </span>
  );
}

export default function StandingsTable({ entries, roundId, onViewSquad, memberActions }: {
  entries: LeagueStanding[]; roundId: number | null; onViewSquad?: (entry: LeagueStanding) => void;
  memberActions?: StandingMemberActions;
}) {
  if (!entries.length) return <p className="py-5 text-center text-sm text-ink-300">אין משתתפים להצגה.</p>;
  return (
    <>
      <table className="hidden w-full table-fixed border-collapse text-sm md:table">
        <caption className="sr-only">טבלת הדירוג</caption>
        <thead>
          <tr className="border-b border-ink-600 text-xs text-ink-300">
            <th scope="col" className="w-16 px-3 py-3 text-start">מקום</th>
            <th scope="col" className="px-3 py-3 text-start">קבוצה ומנהל</th>
            <th scope="col" className="w-28 px-3 py-3 text-center">{roundId === null ? "סה״כ נקודות" : "נקודות במחזור"}</th>
            <th scope="col" className="w-48 px-3 py-3 text-start">נתוני הניקוד</th>
            {memberActions && <th scope="col" className="w-20 px-2 py-3 text-center">ניהול</th>}
          </tr>
        </thead>
        <tbody>
          {entries.map((entry) => (
            <tr key={entry.member_id} aria-current={entry.is_current_user ? "true" : undefined} className={`border-b border-ink-700 ${entry.is_current_user ? "bg-royal-900" : ""}`}>
              <td className="num px-3 py-3 text-xl font-extrabold"><span dir="ltr">{standingView(entry, roundId).rank}</span></td>
              <td className="px-3 py-3"><TeamName entry={entry} roundId={roundId} onViewSquad={onViewSquad} /></td>
              <td className="px-3 py-3 text-center"><Score entry={entry} roundId={roundId} /></td>
              <td className="px-3 py-3 text-xs text-ink-300">{standingView(entry, roundId).note}</td>
              {memberActions && <td className="px-2 py-3 text-center"><MemberAction entry={entry} actions={memberActions} /></td>}
            </tr>
          ))}
        </tbody>
      </table>
      <ol aria-label="טבלת הדירוג" className="divide-y divide-ink-700 border-y border-ink-700 md:hidden">
        {entries.map((entry) => (
          <li key={entry.member_id} aria-current={entry.is_current_user ? "true" : undefined} className={`flex items-start gap-2 px-2 py-3 ${entry.is_current_user ? "bg-royal-900" : ""}`}>
            <span dir="ltr" className="num w-8 shrink-0 text-center text-xl font-extrabold">{standingView(entry, roundId).rank}</span>
            <span className="min-w-0 flex-1">
              <TeamName entry={entry} roundId={roundId} onViewSquad={onViewSquad} />
              <span className="mt-1 block text-xs text-ink-300">{standingView(entry, roundId).note}</span>
              {memberActions && <span className="mt-2 block"><MemberAction entry={entry} actions={memberActions} /></span>}
            </span>
            <span className="w-16 shrink-0 text-center"><Score entry={entry} roundId={roundId} /></span>
          </li>
        ))}
      </ol>
    </>
  );
}
