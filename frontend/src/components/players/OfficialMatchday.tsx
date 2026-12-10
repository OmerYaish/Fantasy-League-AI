"use client";

import { useEffect, useState } from "react";

import Icon from "@/components/ui/Icon";
import { api } from "@/lib/api";
import {
  defaultRound,
  historyCell,
  participationView,
  pointsView,
  roundOptions,
  statRows,
  type OfficialRoundDetail,
  type RoundOption,
  type Tone,
  utcMs,
} from "@/lib/officialPoints";
import { formatPlayerPoints } from "@/lib/format";
import { formatDateTime } from "@/lib/time";

const TONE: Record<Tone, string> = { good: "text-pass", neutral: "text-ink-300", warn: "text-amber", muted: "text-ink-400" };
const POINTS_TONE = { plus: "text-pass", minus: "text-foul", zero: "text-ink-300", unknown: "text-ink-400" } as const;

type Load<T> = { key: string; status: "ready"; value: T } | { key: string; status: "error" } | null;

function useLoad<T>(key: string | null, load: (signal: AbortSignal) => Promise<T>): { status: "idle" | "loading" | "error" } | { status: "ready"; value: T } {
  const [result, setResult] = useState<Load<T>>(null);
  useEffect(() => {
    if (key === null) return;
    const controller = new AbortController();
    load(controller.signal).then(
      (value) => setResult({ key, status: "ready", value }),
      () => {
        if (!controller.signal.aborted) setResult({ key, status: "error" });
      },
    );
    return () => controller.abort();
    // `load` is recreated each render; the key names the request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  if (key === null) return { status: "idle" };
  if (result?.key !== key) return { status: "loading" };
  return result.status === "ready" ? { status: "ready", value: result.value } : { status: "error" };
}

function RoundPicker({ options, selected, onSelect }: { options: RoundOption[]; selected: number; onSelect: (id: number) => void }) {
  return (
    <div role="radiogroup" aria-label="בחירת מחזור" className="flex flex-wrap gap-1.5">
      {options.map((o) => {
        const active = o.round_id === selected;
        const cell = historyCell(o);
        return (
          <button
            key={o.round_id}
            type="button"
            role="radio"
            aria-checked={active}
            onClick={() => onSelect(o.round_id)}
            aria-label={`מחזור ${o.index ?? ""}, ${cell.spoken}`}
            className={`flex min-h-14 min-w-16 flex-col items-center justify-center rounded-md border px-2.5 py-1 transition-colors ${
              active ? "border-royal-500 bg-royal-700 text-snow" : "border-ink-700 bg-ink-900 text-ink-200 hover:border-ink-500"
            }`}
          >
            <span className="text-2xs font-semibold">
              מחזור <span className="num">{o.index ?? "—"}</span>
            </span>
            <span className="num text-lg font-extrabold leading-tight">{cell.value}</span>
            {cell.note && <span className="text-2xs leading-none">{cell.note}</span>}
          </button>
        );
      })}
    </div>
  );
}

/** Whether a statistics breakdown has anything to show (an unavailable one is hidden, never explained). */
const hasStats = (stats: OfficialRoundDetail["stats"]) => statRows(stats, true).length > 0;

function Statistics({ stats }: { stats: OfficialRoundDetail["stats"] }) {
  const [all, setAll] = useState(false);
  const rows = statRows(stats, all);
  const hiddenCount = statRows(stats, true).length - statRows(stats, false).length;
  if (!hasStats(stats)) return null;
  return (
    <div>
      {rows.length > 0 && (
        <table className="w-full text-sm">
          <caption className="sr-only">סטטיסטיקה ונקודות ספורט5 לפי קטגוריה</caption>
          <thead>
            <tr className="border-b border-ink-700 text-xs text-ink-300">
              <th scope="col" className="py-1.5 text-start font-semibold">קטגוריה</th>
              <th scope="col" className="w-16 py-1.5 text-center font-semibold">כמות</th>
              <th scope="col" className="w-16 py-1.5 text-end font-semibold">נקודות</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ink-800">
            {rows.map((r) => (
              <tr key={r.key}>
                <th scope="row" className="py-1.5 text-start font-medium">{r.label}</th>
                <td className="num py-1.5 text-center font-semibold">
                  {r.count}
                  {r.unit === "minutes" && r.count !== "" && <span className="ms-1 text-xs font-normal text-ink-300">דק׳</span>}
                </td>
                <td className={`num py-1.5 text-end font-extrabold ${POINTS_TONE[r.pointsTone]}`}>{r.points}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {hiddenCount > 0 && (
        <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all} className="mt-2 min-h-11 text-sm font-bold text-spark underline-offset-2 hover:underline">
          {all ? "הצג רק קטגוריות עם ערך" : `הצג את כל הקטגוריות (עוד ${hiddenCount})`}
        </button>
      )}
    </div>
  );
}

function Detail({ detail }: { detail: OfficialRoundDetail }) {
  const points = pointsView(detail);
  const who = participationView(detail);
  const captured = utcMs(detail.captured_at);

  const pointsBlock = (
    <div className="min-w-[5.5rem] border-e border-ink-700 pe-4">
      <p className="text-xs font-semibold text-ink-300">נקודות</p>
      <p className="num mt-0.5 text-figure font-extrabold leading-none text-snow">{points.value}</p>
      {points.note && <p className="mt-1 text-xs text-ink-400">{points.note}</p>}
    </div>
  );

  // Nothing captured for this matchday: the points show 0 (presentation only); there is no other detail to show.
  if (detail.status === "not_captured") return <div className="flex items-stretch gap-4">{pointsBlock}</div>;

  return (
    <div className="space-y-3">
      <div className="flex items-stretch gap-4">
        {pointsBlock}
        {who.label && (
          <div className="min-w-0 self-center">
            <p className={`stamp ${TONE[who.tone]}`}>{who.label}</p>
            {who.detail && <p className="mt-0.5 text-sm text-ink-200">{who.detail}</p>}
          </div>
        )}
      </div>

      <Statistics stats={detail.stats} />
      {detail.games.map((game) =>
        hasStats(game.stats) ? (
          <details key={game.fixture_id} className="rounded border border-ink-700 p-3">
            <summary className="cursor-pointer text-sm font-semibold">
              משחק {game.fixture_id} · {formatPlayerPoints(game.points)} נק׳
            </summary>
            <div className="mt-2"><Statistics stats={game.stats} /></div>
          </details>
        ) : (
          <p key={game.fixture_id} className="rounded border border-ink-700 p-3 text-sm font-semibold">
            משחק {game.fixture_id} · {formatPlayerPoints(game.points)} נק׳
          </p>
        ),
      )}

      <p className="text-xs text-ink-400">
        מקור: ספורט5{captured !== null && <> · נקלט {formatDateTime(captured)}</>}
      </p>
    </div>
  );
}

/** Official Sport5 points and statistics of one player, per matchday (read-only). */
export default function OfficialMatchday({ playerId }: { playerId: number }) {
  const [attempt, setAttempt] = useState(0);
  const [chosen, setChosen] = useState<{ player: number; round: number } | null>(null);
  // The clock is read when the data arrives (which matchdays have started), not on every render.
  const base = useLoad(`${playerId}:${attempt}`, (signal) =>
    Promise.all([api.season(signal), api.playerRounds(playerId, signal)]).then(([season, summary]) => roundOptions(season.rounds, summary.rounds, Date.now())),
  );
  const options = base.status === "ready" ? base.value : [];
  const round = chosen?.player === playerId ? chosen.round : defaultRound(options);
  const detail = useLoad(base.status === "ready" && round !== null ? `${playerId}:${round}:${attempt}` : null, (signal) =>
    api.playerRound(playerId, round as number, signal),
  );

  return (
    <section aria-labelledby={`official-${playerId}`} className="space-y-3">
      <h3 id={`official-${playerId}`} className="display text-lg">
        נקודות ספורט5 לפי מחזור
      </h3>

      {(base.status === "loading" || base.status === "idle") && <div className="skeleton h-11" aria-busy="true" />}
      {(base.status === "error" || detail.status === "error") && (
        <div className="notice notice-error" role="alert">
          <Icon name="alert" className="mt-0.5 h-4 w-4 text-foul" />
          <span>
            לא ניתן לטעון את נתוני ספורט5 הרשמיים.
            <button type="button" onClick={() => setAttempt((n) => n + 1)} className="ms-2 font-bold underline">
              נסה שוב
            </button>
          </span>
        </div>
      )}
      {base.status === "ready" && options.length === 0 && <p className="text-sm text-ink-300">אין עדיין מחזורים ששוחקו העונה.</p>}
      {base.status === "ready" && options.length > 0 && !options.some((o) => o.captured) && (
        <p className="text-sm text-ink-300">ספורט5 עדיין לא מסר נקודות רשמיות לשחקן זה העונה.</p>
      )}
      {base.status === "ready" && round !== null && (
        <>
          <RoundPicker options={options} selected={round} onSelect={(r) => setChosen({ player: playerId, round: r })} />
          {detail.status === "loading" && (
            <div className="space-y-2" aria-busy="true">
              <div className="skeleton h-14" />
              <div className="skeleton h-24" />
            </div>
          )}
          {detail.status === "ready" && <Detail key={`${playerId}:${round}`} detail={detail.value} />}
        </>
      )}
    </section>
  );
}
