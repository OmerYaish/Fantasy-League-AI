import { participantsLabel, positionLabel, type LeagueMembership } from "@/lib/leagues";

import LeagueTypeBadge from "./LeagueTypeBadge";

/** One of the user's leagues. Rendered only from real membership data (none exists yet). */
export default function LeagueCard({ membership, onOpen }: { membership: LeagueMembership; onOpen: () => void }) {
  const { league, rank, team_name } = membership;
  return (
    <article className="panel relative overflow-hidden rounded-3xl p-4">
      <span aria-hidden className="absolute inset-y-0 start-0 w-1 bg-gradient-to-b from-royal-400 to-royal-600" />
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="truncate text-lg font-extrabold">{league.name}</h3>
          <p className="mt-0.5 truncate text-xs text-slate-400">{team_name}</p>
        </div>
        <LeagueTypeBadge type={league.type} />
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-2 text-sm">
        <div className="rounded-xl bg-white/[0.04] p-2.5 ring-1 ring-white/10">
          <dt className="text-[11px] text-slate-400">משתתפים</dt>
          <dd className="font-bold">{participantsLabel(league.participant_count)}</dd>
        </div>
        <div className="rounded-xl bg-white/[0.04] p-2.5 ring-1 ring-white/10">
          <dt className="text-[11px] text-slate-400">המיקום שלך</dt>
          <dd className="font-bold">{positionLabel(rank, league.participant_count)}</dd>
        </div>
      </dl>
      <button
        type="button"
        onClick={onOpen}
        className="mt-4 w-full rounded-xl bg-royal-500 py-2.5 text-sm font-bold text-white shadow-lg shadow-royal-600/30 hover:bg-royal-400"
      >
        צפייה בטבלה
      </button>
    </article>
  );
}
