import { participantsLabel } from "@/lib/leagues";
import type { PrivateLeague } from "@/lib/leaguesSource";

import LeagueTypeBadge from "./LeagueTypeBadge";

export default function LeagueCard({ league, onOpen }: { league: PrivateLeague; onOpen: () => void }) {
  return (
    <article className="sheet flex min-w-0 flex-col gap-3 rounded-md p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="display min-w-0 break-words text-lg [overflow-wrap:anywhere]">{league.name}</h3>
        <LeagueTypeBadge type={league.type} />
      </div>
      {league.description && <p className="break-words text-sm text-ink-300 [overflow-wrap:anywhere]">{league.description}</p>}
      <p className="text-sm text-ink-300">{participantsLabel(league.participant_count)}{league.is_admin && " · בניהולך"}</p>
      <button type="button" className="btn btn-primary mt-auto w-full" onClick={onOpen}>פתיחת הליגה</button>
    </article>
  );
}
