import { participantsLabel, positionLabel, type LeagueMembership } from "@/lib/leagues";

import LeagueTypeBadge from "./LeagueTypeBadge";

/** One of the user's leagues. Rendered only from real membership data (none exists yet). */
export default function LeagueCard({ membership, onOpen }: { membership: LeagueMembership; onOpen: () => void }) {
  const { league, rank, team_name } = membership;
  return (
    <article className="sheet lift rounded-md p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="display truncate text-lg">{league.name}</h3>
          <p className="mt-1 truncate text-sm text-ink-300">{team_name}</p>
        </div>
        <LeagueTypeBadge type={league.type} />
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-px overflow-hidden rounded-md border border-ink-700 bg-ink-700 text-sm">
        <div className="bg-ink-900 p-2.5">
          <dt className="text-xs font-semibold text-ink-300">משתתפים</dt>
          <dd className="font-bold">{participantsLabel(league.participant_count)}</dd>
        </div>
        <div className="bg-ink-900 p-2.5">
          <dt className="text-xs font-semibold text-ink-300">המיקום שלך</dt>
          <dd className="font-bold">{positionLabel(rank, league.participant_count)}</dd>
        </div>
      </dl>
      <button
        type="button"
        onClick={onOpen}
        className="btn btn-primary mt-4 w-full"
      >
        צפייה בטבלה
      </button>
    </article>
  );
}
