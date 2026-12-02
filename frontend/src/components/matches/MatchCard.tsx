import { formatKickoffTime, STATUS_LABEL, type MatchStatus } from "@/lib/matches";
import { sport5TimeToMs } from "@/lib/time";
import type { Fixture, Team } from "@/lib/types";

import ClubBadge from "./ClubBadge";

/** Status text colours: finished recedes, upcoming carries the highlight, uncertain states warn. */
export const STATUS_STYLE: Record<MatchStatus, string> = {
  finished: "text-ink-300",
  awaiting: "text-amber",
  upcoming: "text-spark",
  unscheduled: "text-ink-400",
  unknown: "text-ink-400",
};

/** One side of a fixture row: the name on the outside, the crest next to the score. */
function TeamSide({ team, side, dim }: { team: Team | undefined; side: "home" | "away"; dim: boolean }) {
  const name = (
    <span className={`line-clamp-2 min-w-0 text-sm font-bold leading-snug sm:text-base ${dim ? "text-ink-300" : "text-snow"} ${side === "home" ? "text-start" : "text-end"}`}>
      {team?.name ?? "קבוצה לא ידועה"}
    </span>
  );
  const crest = <ClubBadge team={team} size={28} />;
  return (
    <div className={`flex min-w-0 items-center gap-2.5 sm:gap-3 ${side === "home" ? "justify-start" : "justify-end"}`}>
      {side === "home" ? (
        <>
          {name}
          {crest}
        </>
      ) : (
        <>
          {crest}
          {name}
        </>
      )}
    </div>
  );
}

/** Score in reading order: in RTL the first (home) number sits beside the home team. The losing side dims. */
export function Score({ fixture, size = "md" }: { fixture: Fixture; size?: "md" | "lg" }) {
  const a = fixture.team_a_goals;
  const b = fixture.team_b_goals;
  const type = size === "lg" ? "text-5xl" : "text-figure";
  const tone = (mine: number | null, theirs: number | null) => (mine !== null && theirs !== null && mine < theirs ? "text-ink-400" : "text-white");
  return (
    <span className={`flex items-center gap-2 font-extrabold leading-none ${type}`} aria-label={`תוצאה: ${a ?? "?"} - ${b ?? "?"}`}>
      <span className={`num ${tone(a, b)}`}>{a ?? "?"}</span>
      <span aria-hidden className="num text-[0.6em] font-bold text-ink-500">
        –
      </span>
      <span className={`num ${tone(b, a)}`}>{b ?? "?"}</span>
    </span>
  );
}

export function ShootoutNote({ fixture }: { fixture: Fixture }) {
  const a = fixture.team_a_shootout_goals;
  const b = fixture.team_b_shootout_goals;
  if (a == null || b == null || (a === 0 && b === 0)) return null;
  return (
    <span className="text-xs font-semibold text-ink-300">
      פנדלים <span className="num">{a}:{b}</span>
    </span>
  );
}

const lost = (mine: number | null, theirs: number | null) => mine !== null && theirs !== null && mine < theirs;

/** One fixture as a row of the fixture board. */
export default function MatchCard({
  fixture,
  home,
  away,
  status,
  selected,
  onOpen,
}: {
  fixture: Fixture;
  home: Team | undefined;
  away: Team | undefined;
  status: MatchStatus;
  selected: boolean;
  onOpen: () => void;
}) {
  const kickoff = sport5TimeToMs(fixture.kickoff);
  const finished = status === "finished";
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-pressed={selected}
      aria-label={`${home?.name ?? "קבוצה לא ידועה"} נגד ${away?.name ?? "קבוצה לא ידועה"}, ${STATUS_LABEL[status]}. פתיחת פרטי המשחק`}
      className={`w-full px-3 py-3.5 text-start transition-colors sm:px-5 ${selected ? "bg-royal-950" : "hover:bg-ink-800"}`}
    >
      <div className="grid grid-cols-[minmax(0,1fr)_5.25rem_minmax(0,1fr)] items-center gap-2 sm:grid-cols-[minmax(0,1fr)_8rem_minmax(0,1fr)]">
        <TeamSide team={home} side="home" dim={finished && lost(fixture.team_a_goals, fixture.team_b_goals)} />
        <div className="flex flex-col items-center gap-1">
          {finished ? (
            <Score fixture={fixture} />
          ) : (
            <span className="num text-figure font-extrabold leading-none text-snow">{kickoff !== null ? formatKickoffTime(kickoff) : "--:--"}</span>
          )}
          <ShootoutNote fixture={fixture} />
          <span className={`text-xs font-semibold ${STATUS_STYLE[status]}`}>
            {STATUS_LABEL[status]}
            {finished && kickoff !== null && <span className="num ms-1 text-ink-400">{formatKickoffTime(kickoff)}</span>}
          </span>
        </div>
        <TeamSide team={away} side="away" dim={finished && lost(fixture.team_b_goals, fixture.team_a_goals)} />
      </div>
    </button>
  );
}
