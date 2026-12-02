"use client";

import { useState } from "react";

import Icon from "@/components/ui/Icon";
import { STAT_LABEL } from "@/lib/format";
import type { PlayerMatch, PlayerRoundPoints } from "@/lib/types";

const APPEARANCE_NOTE: Record<string, string> = {
  official: "השתתפות מאומתת בנתוני ספורט5",
  verified: "השתתפות תואמת לנתוני ספורט5",
  rejected: "לפי ספורט5 השחקן לא שותף במשחק",
  uncertain: "השתתפות לא ודאית",
  unverified: "השתתפות לא אומתה",
};

function roundPoints(r: PlayerRoundPoints): { value: number | null; reconstructed: boolean } {
  if (r.official_points !== null) return { value: r.official_points, reconstructed: false };
  if (r.reconstructed_points !== null && r.reconstructed_points !== undefined) return { value: r.reconstructed_points, reconstructed: true };
  return { value: null, reconstructed: false };
}

function MatchBreakdown({ match, teamName }: { match: PlayerMatch; teamName: (id: number | null) => string }) {
  const components = Object.entries(match.reconstructed_components ?? {}).filter(([, points]) => points !== 0);
  return (
    <div className="rounded-md bg-ink-950 p-3 text-sm">
      <p className="font-medium">מול {teamName(match.opponent_team_id)}</p>
      <ul className="mt-1 space-y-0.5 text-ink-200">
        {match.minutes !== null && match.minutes !== undefined && (
          <li>
            {match.started ? "פתח בהרכב" : "נכנס כמחליף"} · <span className="num">{match.minutes}</span> דקות
          </li>
        )}
        {match.appearance_status && <li className="text-ink-300">{APPEARANCE_NOTE[match.appearance_status]}</li>}
      </ul>
      {match.reconstructed_components ? (
        components.length > 0 ? (
          <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1">
            {components.map(([key, points]) => (
              <div key={key} className="flex justify-between gap-2">
                <dt className="text-ink-300">{STAT_LABEL[key] ?? key}</dt>
                <dd className="num font-semibold">{points === null ? "לא ידוע" : points > 0 ? `+${points}` : points}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="mt-2 text-ink-300">ללא אירועי ניקוד</p>
        )
      ) : (
        <p className="mt-2 text-ink-300">פירוט אירועי הניקוד אינו זמין למשחק זה</p>
      )}
    </div>
  );
}

/** Points per matchday; a matchday expands to the scoring events of its matches when available. */
export default function MatchdayPoints({
  rounds,
  matches,
  teamName,
}: {
  rounds: PlayerRoundPoints[];
  matches: PlayerMatch[];
  teamName: (id: number | null) => string;
}) {
  const [open, setOpen] = useState<number | null>(null);
  if (rounds.length === 0) return <p className="text-sm text-ink-300">אין נקודות מחזור עדיין העונה.</p>;
  const sorted = [...rounds].sort((a, b) => (a.round_index ?? a.round_id) - (b.round_index ?? b.round_id));
  return (
    <ul className="divide-y divide-ink-700 overflow-hidden rounded-md border border-ink-700">
      {sorted.map((r) => {
        const { value } = roundPoints(r);
        const roundMatches = matches.filter((m) => m.round_id === r.round_id);
        const expanded = open === r.round_id;
        return (
          <li key={r.round_id}>
            <button
              type="button"
              onClick={() => setOpen(expanded ? null : r.round_id)}
              aria-expanded={expanded}
              className="flex min-h-11 w-full items-center justify-between gap-2 px-3 py-2 text-sm hover:bg-ink-800"
            >
              <span>
                מחזור <span className="num">{r.round_index ?? "—"}</span>
              </span>
              <span className="flex items-center gap-2">
                <span className="num min-w-9 text-center text-lg font-extrabold text-white">{value ?? "—"}</span>
                <span aria-hidden className={`text-ink-300 transition-transform ${expanded ? "rotate-180" : ""}`}>
                  <Icon name="chevron" className="h-4 w-4" />
                </span>
              </span>
            </button>
            {expanded && (
              <div className="space-y-2 px-3 pb-3">
                {roundMatches.length > 0 ? (
                  roundMatches.map((m) => <MatchBreakdown key={m.fixture_id} match={m} teamName={teamName} />)
                ) : (
                  <p className="text-sm text-ink-300">אין פירוט משחקים למחזור זה</p>
                )}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
