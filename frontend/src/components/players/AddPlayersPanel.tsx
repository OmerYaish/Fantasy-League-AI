"use client";

import { useEffect, useMemo, useState } from "react";

import { formatPoints, formatPrice, POSITION_LABEL } from "@/lib/format";
import type { SlotTarget } from "@/lib/lineup";
import type { Player, Team } from "@/lib/types";

import PlayerDetails from "./PlayerDetails";
import PlayerFilters, { EMPTY_FILTERS, filterPlayers, type PlayerFilterValues } from "./PlayerFilters";
import PlayerPortrait from "./PlayerPortrait";

const PAGE = 50;

function PlayerRow({
  player,
  club,
  inSquad,
  onDetails,
  onAdd,
}: {
  player: Player;
  club: Team | undefined;
  inSquad: boolean;
  onDetails: () => void;
  onAdd: () => void;
}) {
  return (
    <li className={`flex items-center gap-3 rounded-2xl p-2 ring-1 transition-colors ${inSquad ? "bg-royal-500/10 ring-royal-400/25" : "bg-white/[0.04] ring-white/10 hover:bg-white/[0.08]"}`}>
      <button type="button" onClick={onDetails} className="flex min-w-0 flex-1 items-center gap-3 text-start" aria-label={`פרטי ${player.name ?? ""}`}>
        <PlayerPortrait src={player.image_url} clubLogo={club?.logo_url} size={44} />
        <span className="min-w-0">
          <span className="block truncate font-semibold">{player.name ?? "—"}</span>
          <span className="block truncate text-xs text-slate-400">
            {club?.name ?? "—"} · {player.position ? POSITION_LABEL[player.position] : "—"}
            {inSquad && <span className="ms-1.5 rounded bg-royal-500/30 px-1.5 text-[10px] font-bold text-white">בקבוצה</span>}
          </span>
        </span>
      </button>
      <span className="w-[4.25rem] rounded-lg bg-royal-500/15 py-1 text-center text-sm font-bold tabular-nums text-white">{formatPrice(player.price)}</span>
      <span className="w-9 text-center text-sm font-semibold tabular-nums text-slate-300" title="נקודות העונה">
        {formatPoints(player.official_points)}
      </span>
      {/* Every player stays listed; whether the addition is allowed is checked when "+" is pressed. */}
      <button
        type="button"
        onClick={onAdd}
        aria-label={`הוספת ${player.name ?? "השחקן"} לקבוצה`}
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-royal-500 text-lg font-bold leading-none text-white shadow-md shadow-royal-600/30 hover:bg-royal-400"
      >
        +
      </button>
    </li>
  );
}

/** Player selection for an empty slot. The clicked "+" (`target`) decides starter or bench. */
export default function AddPlayersPanel({
  target,
  players,
  teams,
  clubs,
  teamName,
  squadIds,
  onSelect,
  onClose,
}: {
  target: SlotTarget;
  players: Player[];
  teams: Team[];
  clubs: Map<number, Team>;
  teamName: (id: number | null) => string;
  squadIds: Set<number>;
  onSelect: (player: Player) => string | null; // returns a Hebrew reason when the addition is not allowed
  onClose: () => void;
}) {
  const [filters, setFilters] = useState<PlayerFilterValues>({ ...EMPTY_FILTERS, position: target.position });
  const [limit, setLimit] = useState(PAGE);
  const [detailsId, setDetailsId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const tryAdd = (player: Player) => setError(onSelect(player));

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const sortedTeams = useMemo(() => [...teams].sort((a, b) => (a.name ?? "").localeCompare(b.name ?? "", "he")), [teams]);
  const prices = useMemo(
    () => [...new Set(players.map((p) => p.price).filter((p): p is number => p !== null))].sort((a, b) => a - b),
    [players],
  );
  const results = useMemo(() => filterPlayers(players, filters), [players, filters]);
  const detailsPlayer = detailsId === null ? undefined : players.find((p) => p.id === detailsId);

  return (
    <>
      <div aria-hidden onClick={onClose} className="fixed inset-0 z-40 bg-black/65 backdrop-blur-[2px]" />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="הוספת שחקנים"
        className="fixed inset-y-0 end-0 z-50 flex w-full max-w-lg flex-col border-s border-white/10 bg-navy-900 shadow-2xl shadow-black/60"
      >
        <header className="relative overflow-hidden bg-gradient-to-bl from-royal-600 to-navy-800 p-4">
          <div className="relative flex items-center justify-between gap-2">
            <div>
              <h2 className="text-xl font-extrabold">הוספת שחקנים</h2>
              <p className="mt-0.5 inline-flex items-center gap-1.5 rounded-full bg-black/25 px-2.5 py-0.5 text-xs font-semibold text-white/90">
                {target.kind === "starter" ? "להרכב הפותח" : "לספסל"} · {POSITION_LABEL[target.position]}
              </p>
            </div>
            <button type="button" onClick={onClose} className="rounded-xl bg-black/20 px-3 py-1.5 text-sm text-white hover:bg-black/35">
              סגירה ✕
            </button>
          </div>
        </header>
        {error && (
          <div role="alert" className="flex items-start justify-between gap-3 border-b border-rose-400/30 bg-rose-500/15 px-4 py-3 text-sm font-semibold text-rose-100">
            <span>{error}</span>
            <button type="button" onClick={() => setError(null)} aria-label="סגירת ההודעה" className="text-rose-200 hover:text-white">
              ✕
            </button>
          </div>
        )}

        {detailsId !== null ? (
          <div className="flex-1 overflow-y-auto p-4">
            <button type="button" onClick={() => setDetailsId(null)} className="mb-3 rounded-xl bg-white/5 px-3 py-1.5 text-sm font-semibold text-royal-400 hover:bg-white/10">
              → חזרה לרשימה
            </button>
            <PlayerDetails
              playerId={detailsId}
              fallback={detailsPlayer}
              teamName={teamName}
              clubs={clubs}
              actions={
                detailsPlayer && (
                  <button
                    type="button"
                    onClick={() => tryAdd(detailsPlayer)}
                    className="w-full rounded-xl bg-royal-500 py-2.5 text-sm font-bold text-white hover:bg-royal-400"
                  >
                    הוספה {target.kind === "starter" ? "להרכב הפותח" : "לספסל"}
                  </button>
                )
              }
            />
          </div>
        ) : (
          <>
            <div className="space-y-2 border-b border-white/10 p-4">
              <PlayerFilters
                values={filters}
                onChange={(v) => {
                  setFilters(v);
                  setLimit(PAGE);
                }}
                teams={sortedTeams}
                prices={prices}
              />
              <p className="text-xs text-slate-400">
                <span className="tabular-nums">{results.length}</span> שחקנים · ממוינים לפי מחיר, מהיקר לזול
              </p>
            </div>
            <div className="flex-1 overflow-y-auto p-4">
              {results.length === 0 ? (
                <p className="text-center text-sm text-slate-400">לא נמצאו שחקנים התואמים לסינון</p>
              ) : (
                <>
                  <div className="mb-1.5 flex gap-3 px-2 text-[11px] font-semibold text-slate-500">
                    <span className="flex-1">שחקן</span>
                    <span className="w-[4.25rem] text-center">מחיר</span>
                    <span className="w-9 text-center">נק׳</span>
                    <span className="w-8" />
                  </div>
                  <ul className="space-y-1.5">
                    {results.slice(0, limit).map((p) => (
                      <PlayerRow
                        key={p.id}
                        player={p}
                        club={clubs.get(p.team_id)}
                        inSquad={squadIds.has(p.id)}
                        onDetails={() => setDetailsId(p.id)}
                        onAdd={() => tryAdd(p)}
                      />
                    ))}
                  </ul>
                  {limit < results.length && (
                    <button type="button" onClick={() => setLimit((n) => n + PAGE)} className="mt-3 w-full rounded-xl bg-white/5 py-2.5 text-sm font-semibold ring-1 ring-white/10 hover:bg-white/10">
                      הצגת שחקנים נוספים
                    </button>
                  )}
                </>
              )}
            </div>
            <footer className="border-t border-white/10 p-3 text-center text-xs text-slate-500">
              השחקן יתווסף לטיוטת הקבוצה בדף זה בלבד. יש לשמור את הקבוצה כדי לשמור את השינויים מקומית.
            </footer>
          </>
        )}
      </div>
    </>
  );
}
