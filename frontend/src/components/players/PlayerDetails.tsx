"use client";

import { useEffect, useState } from "react";

import Icon from "@/components/ui/Icon";
import { api, ApiError } from "@/lib/api";
import { formatAverage, formatPoints, formatPrice, POSITION_LABEL } from "@/lib/format";
import { formatDateTime, sport5TimeToMs } from "@/lib/time";
import type { Player, PlayerDetail, Team } from "@/lib/types";

import MatchdayPoints from "./MatchdayPoints";
import PlayerPortrait, { Crest } from "./PlayerPortrait";

type LoadState = { status: "loading" } | { status: "ready"; detail: PlayerDetail } | { status: "error"; message: string };

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div className="bg-ink-900 px-3 py-2.5">
      <dt className="text-xs font-semibold text-ink-300">{label}</dt>
      <dd className="num mt-0.5 text-figure font-extrabold leading-none">{value}</dd>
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
    <div>
      {player && (
        <div className="relative flex items-end gap-4 band px-5 pb-5 pt-8">
          <div className="relative">
            <PlayerPortrait src={player.image_url} portrait={player.portrait_url} clubLogo={clubs.get(player.team_id)?.logo_url} size={96} />
          </div>
          <div className="relative min-w-0 pb-1">
            <h2 className="display mt-2 text-xl [overflow-wrap:anywhere]">{player.name ?? "—"}</h2>
            <p className="mt-1 flex items-center gap-3 text-sm text-ink-200">
              {player.position ? POSITION_LABEL[player.position] : "עמדה לא ידועה"} · {teamName(player.team_id)}
              <span className="num text-base font-extrabold text-white">{formatPrice(player.price)}</span>
            </p>
          </div>
        </div>
      )}

      <div className="space-y-5 px-5 pb-5 pt-4">
      {state.status === "loading" && (
        <div className="space-y-2" aria-busy="true">
          <div className="skeleton h-16" />
          <div className="skeleton h-12" />
          <p className="text-sm text-ink-300">טוען פרטי שחקן…</p>
        </div>
      )}
      {state.status === "error" && (
        <div className="notice notice-error">
          <Icon name="alert" className="mt-0.5 h-4 w-4 text-foul" />
          <span>
            לא ניתן לטעון את פרטי השחקן: {state.message}
            <button type="button" onClick={() => setAttempt((n) => n + 1)} className="ms-2 font-bold underline">
              נסה שוב
            </button>
          </span>
        </div>
      )}

      {stats && (
        <>
          <dl className="grid grid-cols-3 gap-px overflow-hidden rounded-md border border-ink-700 bg-ink-700">
            <Figure label="נקודות העונה" value={formatPoints(stats.official_points)} />
            <Figure label="ממוצע להופעה" value={formatAverage(stats.average_points)} />
            <Figure label="הופעות" value={formatPoints(stats.appearances)} />
          </dl>
          <div className="flex items-center gap-3 rounded-md border border-ink-700 px-3 py-2.5">
            {next && <Crest src={clubs.get(next.opponent_team_id)?.logo_url} size={36} />}
            <div className="min-w-0 text-sm">
              <p className="text-xs font-semibold text-ink-300">המשחק הבא</p>
              {next ? (
                <p>
                  {next.is_home ? "בבית מול " : "בחוץ מול "}
                  <span className="font-bold">{teamName(next.opponent_team_id)}</span>
                  {nextKickoff !== null && <span className="block text-xs text-ink-300">{formatDateTime(nextKickoff)}</span>}
                </p>
              ) : (
                <p>אין משחק מתוכנן</p>
              )}
            </div>
          </div>
          <section>
            <h3 className="display mb-2 text-lg">נקודות לפי מחזור</h3>
            <MatchdayPoints rounds={stats.rounds} matches={stats.matches} teamName={teamName} />
          </section>
        </>
      )}

      {actions && <div className="border-t border-ink-700 pt-4">{actions}</div>}
      </div>
    </div>
  );
}
