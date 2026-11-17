"use client";

import { useState } from "react";

import { participantsLabel, rankStandings, standingsStatus, type LeagueDataState, type LeagueStandings, type LeagueType, type StandingsView } from "@/lib/leagues";
import { orderedRounds } from "@/lib/matches";
import type { Round } from "@/lib/types";

import LeagueTypeBadge from "./LeagueTypeBadge";
import StandingsTable from "./StandingsTable";

function TrophyIcon() {
  return (
    <svg viewBox="0 0 48 48" aria-hidden className="h-12 w-12 text-royal-400/70">
      <path d="M15 8h18v8a9 9 0 0 1-18 0z" fill="currentColor" opacity=".35" />
      <path d="M15 8h18v8a9 9 0 0 1-18 0zM15 11H9a5 5 0 0 0 6 6M33 11h6a5 5 0 0 1-6 6M24 25v7M17 40h14l-2-8H19z" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
    </svg>
  );
}

/**
 * League page body: header, overall/matchday switch and standings. Works with real data once it
 * exists; until then `standings` is "unavailable" and a no-data state is shown.
 */
export default function LeagueDetails({
  name,
  description,
  type,
  participantCount,
  standings,
  rounds,
  currentRoundId,
  badge,
}: {
  name: string;
  description: string | null;
  type: LeagueType;
  participantCount: number | null; // null: unknown (no saved league)
  standings: LeagueDataState<LeagueStandings>;
  rounds: Round[] | null; // the season's matchdays, from the existing season endpoint
  currentRoundId: number | null;
  badge?: React.ReactNode;
}) {
  const ordered = rounds ? orderedRounds(rounds) : [];
  const [mode, setMode] = useState<"overall" | "round">("overall");
  const [roundId, setRoundId] = useState<number | null>(currentRoundId ?? ordered[0]?.id ?? null);
  const selectedRound = ordered.find((r) => r.id === roundId);
  const roundLabel = selectedRound?.index ? `מחזור ${selectedRound.index}` : "נק׳ מחזור";
  const view: StandingsView = mode === "round" && roundId !== null ? { kind: "round", roundId } : { kind: "overall" };
  const status = standingsStatus(standings);

  return (
    <section className="panel overflow-hidden rounded-3xl" aria-label={`ליגה: ${name}`}>
      <header className="relative bg-gradient-to-bl from-royal-600/60 via-navy-800 to-navy-900 p-4 sm:p-5">
        <div className="flex flex-wrap items-center gap-2">
          <LeagueTypeBadge type={type} />
          {badge}
        </div>
        <h2 className="mt-2 break-words text-2xl font-extrabold">{name}</h2>
        {description && <p className="mt-1 whitespace-pre-line break-words text-sm text-slate-300">{description}</p>}
        <p className="mt-2 text-xs text-slate-400">
          {participantCount === null ? "מספר המשתתפים אינו זמין" : participantsLabel(participantCount)}
        </p>
      </header>

      <div className="space-y-3 p-3 sm:p-4">
        <div role="tablist" aria-label="סוג הטבלה" className="grid grid-cols-2 gap-1 rounded-2xl bg-navy-950/60 p-1">
          {(
            [
              ["overall", "טבלה כללית"],
              ["round", "לפי מחזור"],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              role="tab"
              aria-selected={mode === value}
              onClick={() => setMode(value)}
              className={`rounded-xl py-2.5 text-sm font-bold transition-colors ${mode === value ? "bg-royal-500 text-white shadow" : "text-slate-300 hover:bg-white/5"}`}
            >
              {label}
            </button>
          ))}
        </div>

        {mode === "round" &&
          (ordered.length ? (
            <div role="group" aria-label="בחירת מחזור" className="grid grid-cols-8 gap-1.5">
              {ordered.map((r) => (
                <button
                  key={r.id}
                  type="button"
                  onClick={() => setRoundId(r.id)}
                  aria-pressed={r.id === roundId}
                  aria-label={`מחזור ${r.index ?? ""}`}
                  className={`relative h-10 rounded-xl text-sm font-bold tabular-nums ${
                    r.id === roundId ? "bg-royal-500 text-white" : "bg-white/[0.04] text-slate-300 ring-1 ring-white/10 hover:bg-white/10"
                  }`}
                >
                  {r.index ?? "?"}
                  {r.id === currentRoundId && <span aria-hidden className="absolute top-1 end-1 h-1.5 w-1.5 rounded-full bg-accent" />}
                </button>
              ))}
            </div>
          ) : (
            <p className="text-xs text-slate-400">רשימת המחזורים אינה זמינה כרגע.</p>
          ))}

        {status === "ready" && standings.status === "ready" ? (
          <StandingsTable rows={rankStandings(standings.data.entries, view)} roundId={roundId} roundLabel={roundLabel} />
        ) : (
          <div className="flex flex-col items-center rounded-2xl border border-dashed border-white/15 px-4 py-8 text-center">
            <TrophyIcon />
            <p className="mt-2 font-bold">
              {status === "empty" ? "אין עדיין משתתפים בליגה" : "טבלת הדירוג אינה זמינה עדיין"}
            </p>
            <p className="mt-1 max-w-sm text-sm text-slate-400">
              {status === "empty"
                ? "הטבלה תתמלא כשקבוצות יצטרפו לליגה."
                : standings.status === "unavailable"
                  ? `${standings.reason} כשיתווספו, יוצגו כאן המקום, שם הקבוצה, נקודות ${mode === "round" ? roundLabel : "המחזור"} וסך הנקודות.`
                  : ""}
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
