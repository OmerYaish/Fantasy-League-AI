"use client";

import { useEffect, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { formatAverage, formatPoints, formatPrice, POSITION_LABEL } from "@/lib/format";
import { formatDateTime, sport5TimeToMs } from "@/lib/time";
import type { Player, PlayerDetail, Team } from "@/lib/types";

import MatchdayPoints from "./MatchdayPoints";
import PlayerPortrait from "./PlayerPortrait";

type LoadState = { status: "loading" } | { status: "ready"; detail: PlayerDetail } | { status: "error"; message: string };

function Figure({ label, value, highlight = false }: { label: string; value: string; highlight?: boolean }) {
  return (
    <div className={`rounded-2xl px-3 py-2.5 text-center ${highlight ? "bg-royal-500/20 ring-1 ring-royal-400/30" : "bg-white/5 ring-1 ring-white/10"}`}>
      <dt className="text-[11px] text-slate-400">{label}</dt>
      <dd className="text-xl font-extrabold tabular-nums">{value}</dd>
    </div>
  );
}

/** Player information from GET /api/players/{id}. `actions` is reserved for squad actions (captain, bench). */
export default function PlayerDetails({
  playerId,
  fallback,
  teamName,
  clubs,
  actions,
}: {
  playerId: number;
  fallback?: Player; // list data shown while the details load
  teamName: (id: number | null) => string;
  clubs: Map<number, Team>;
  actions?: React.ReactNode;
}) {
  const [attempt, setAttempt] = useState(0);
  const key = `${playerId}:${attempt}`;
  // Results are tagged with the request they answer; anything else means that request is still loading.
  const [result, setResult] = useState<{ key: string; state: LoadState } | null>(null);
  const state: LoadState = result?.key === key ? result.state : { status: "loading" };

  useEffect(() => {
    const controller = new AbortController();
    api
      .player(playerId, controller.signal)
      .then((detail) => setResult({ key, state: { status: "ready", detail } }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        const message = err instanceof ApiError && err.status === 404 ? "השחקן לא נמצא" : err instanceof Error ? err.message : "שגיאה";
        setResult({ key, state: { status: "error", message } });
      });
    return () => controller.abort();
  }, [playerId, key]);

  const player = state.status === "ready" ? state.detail.player : fallback;
  const stats = state.status === "ready" ? state.detail.statistics : null;
  const next = state.status === "ready" ? state.detail.upcoming_fixtures[0] : undefined;
  const nextKickoff = next ? sport5TimeToMs(next.fixture.kickoff) : null;

  return (
    <div className="space-y-4">
      {player && (
        <div className="relative overflow-hidden rounded-3xl bg-gradient-to-bl from-royal-600/40 via-navy-800 to-navy-900 p-4 ring-1 ring-white/10">
          <div aria-hidden className="pointer-events-none absolute -end-10 -top-10 h-40 w-40 rounded-full bg-royal-500/25 blur-2xl" />
          <div className="relative flex items-center gap-4">
            <PlayerPortrait src={player.image_url} clubLogo={clubs.get(player.team_id)?.logo_url} size={88} />
            <div className="min-w-0">
              <p className="text-xs font-semibold text-royal-400">{player.position ? POSITION_LABEL[player.position] : "עמדה לא ידועה"}</p>
              <h2 className="truncate text-2xl font-extrabold leading-tight">{player.name ?? "—"}</h2>
              <p className="text-sm text-slate-300">{teamName(player.team_id)}</p>
              <p className="mt-1 inline-block rounded-full bg-white/10 px-2.5 py-0.5 text-sm font-bold">{formatPrice(player.price)}</p>
            </div>
          </div>
        </div>
      )}

      {state.status === "loading" && (
        <div className="space-y-2" aria-busy="true">
          <div className="h-16 animate-pulse rounded-2xl bg-white/5" />
          <div className="h-10 animate-pulse rounded-2xl bg-white/5" />
          <p className="text-sm text-slate-400">טוען פרטי שחקן…</p>
        </div>
      )}
      {state.status === "error" && (
        <div className="rounded-2xl border border-rose-400/30 bg-rose-400/10 p-3 text-sm text-rose-200">
          לא ניתן לטעון את פרטי השחקן: {state.message}
          <button type="button" onClick={() => setAttempt((n) => n + 1)} className="ms-2 underline">
            נסה שוב
          </button>
        </div>
      )}

      {stats && (
        <>
          <dl className="grid grid-cols-3 gap-2">
            <Figure label="נקודות העונה" value={formatPoints(stats.official_points)} highlight />
            <Figure label="ממוצע להופעה" value={formatAverage(stats.average_points)} />
            <Figure label="הופעות" value={formatPoints(stats.appearances)} />
          </dl>
          <div className="flex items-center gap-3 rounded-2xl bg-white/5 px-3 py-2.5 ring-1 ring-white/10">
            {next && clubs.get(next.opponent_team_id)?.logo_url ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={clubs.get(next.opponent_team_id)!.logo_url!} alt="" className="h-9 w-9 shrink-0 rounded-full bg-white p-1 object-contain" />
            ) : null}
            <div className="min-w-0 text-sm">
              <p className="text-[11px] text-slate-400">המשחק הבא</p>
              {next ? (
                <p>
                  {next.is_home ? "בבית מול " : "בחוץ מול "}
                  <span className="font-bold">{teamName(next.opponent_team_id)}</span>
                  {nextKickoff !== null && <span className="block text-xs text-slate-400">{formatDateTime(nextKickoff)}</span>}
                </p>
              ) : (
                <p>אין משחק מתוכנן</p>
              )}
            </div>
          </div>
          <section>
            <h3 className="mb-2 text-sm font-bold text-slate-200">נקודות לפי מחזור</h3>
            <MatchdayPoints rounds={stats.rounds} matches={stats.matches} teamName={teamName} />
          </section>
        </>
      )}

      {actions && <div className="border-t border-white/10 pt-4">{actions}</div>}
    </div>
  );
}
