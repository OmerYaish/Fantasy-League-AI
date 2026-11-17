import { formatKickoffTime, STATUS_LABEL, type MatchStatus } from "@/lib/matches";
import { sport5TimeToMs } from "@/lib/time";
import type { Fixture, Team } from "@/lib/types";

import ClubBadge from "./ClubBadge";

export const STATUS_STYLE: Record<MatchStatus, string> = {
  finished: "bg-white/10 text-slate-200",
  awaiting: "bg-amber-400/15 text-amber-200",
  upcoming: "bg-royal-500/20 text-royal-400",
  unscheduled: "bg-white/5 text-slate-400",
  unknown: "bg-white/5 text-slate-400",
};

function TeamSide({ team, side }: { team: Team | undefined; side: "home" | "away" }) {
  return (
    <div
      className={`flex min-w-0 flex-col items-center gap-1.5 text-center sm:gap-3 ${
        side === "home" ? "sm:flex-row" : "sm:flex-row-reverse"
      }`}
    >
      <ClubBadge team={team} size={40} />
      <span className={`line-clamp-2 text-sm font-bold leading-tight sm:text-base ${side === "home" ? "sm:text-start" : "sm:text-end"}`}>
        {team?.name ?? "קבוצה לא ידועה"}
      </span>
    </div>
  );
}

/** Score boxes in reading order: in RTL the first (home) box sits beside the home team. */
export function Score({ fixture, size = "md" }: { fixture: Fixture; size?: "md" | "lg" }) {
  const a = fixture.team_a_goals;
  const b = fixture.team_b_goals;
  const box = size === "lg" ? "h-14 w-12 text-4xl" : "h-10 w-9 text-2xl";
  const tone = (mine: number | null, theirs: number | null) =>
    mine !== null && theirs !== null && mine < theirs ? "bg-navy-950/70 text-slate-400" : "bg-white text-navy-950";
  return (
    <span className="flex items-center gap-1.5" aria-label={`תוצאה: ${a ?? "?"} - ${b ?? "?"}`}>
      <span className={`flex items-center justify-center rounded-lg font-extrabold tabular-nums ${box} ${tone(a, b)}`}>{a ?? "?"}</span>
      <span aria-hidden className="text-slate-500">:</span>
      <span className={`flex items-center justify-center rounded-lg font-extrabold tabular-nums ${box} ${tone(b, a)}`}>{b ?? "?"}</span>
    </span>
  );
}

export function ShootoutNote({ fixture }: { fixture: Fixture }) {
  const a = fixture.team_a_shootout_goals;
  const b = fixture.team_b_shootout_goals;
  if (a == null || b == null || (a === 0 && b === 0)) return null;
  return (
    <span className="text-[11px] text-slate-400">
      פנדלים <span className="tabular-nums">{a}:{b}</span>
    </span>
  );
}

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
      className={`group relative w-full overflow-hidden rounded-2xl p-3 text-start transition-all focus:outline-none focus-visible:ring-2 focus-visible:ring-royal-400 sm:p-4 ${
        finished ? "panel" : "bg-navy-850/60 ring-1 ring-royal-400/25"
      } ${selected ? "ring-2 ring-royal-400" : "hover:-translate-y-0.5 hover:ring-royal-400/50"}`}
    >
      <span
        aria-hidden
        className={`absolute inset-y-0 start-0 w-1 ${finished ? "bg-slate-500/40" : status === "awaiting" ? "bg-amber-400/70" : "bg-royal-500"}`}
      />
      <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2 sm:gap-3">
        <TeamSide team={home} side="home" />
        <div className="flex min-w-[5.5rem] flex-col items-center gap-1.5">
          {finished ? (
            <Score fixture={fixture} />
          ) : (
            <span className="rounded-xl bg-royal-500/10 px-3 py-1.5 text-xl font-extrabold tabular-nums text-white ring-1 ring-royal-400/30">
              {kickoff !== null ? formatKickoffTime(kickoff) : "--:--"}
            </span>
          )}
          <ShootoutNote fixture={fixture} />
          <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${STATUS_STYLE[status]}`}>
            {STATUS_LABEL[status]}
            {finished && kickoff !== null && <span className="tabular-nums text-slate-400"> · {formatKickoffTime(kickoff)}</span>}
          </span>
        </div>
        <TeamSide team={away} side="away" />
      </div>
    </button>
  );
}
