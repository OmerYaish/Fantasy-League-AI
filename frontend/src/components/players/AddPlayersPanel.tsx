"use client";

import { useEffect, useMemo, useState } from "react";

import { api } from "@/lib/api";
import { formatPlayerPoints, formatPrice, POSITION_LABEL } from "@/lib/format";
import type { SlotTarget, Squad } from "@/lib/lineup";
import {
  recommendationKey,
  recommendationRequest,
  recommendationsState,
  type RecommendationsResponse,
  type RecommendationsState,
} from "@/lib/recommendations";
import type { Player, Team } from "@/lib/types";
import { useScrollLock } from "@/lib/useScrollLock";

import Icon from "@/components/ui/Icon";
import Modal from "@/components/ui/Modal";

import PlayerDetails from "./PlayerDetails";
import PlayerFilters, { EMPTY_FILTERS, filterPlayers, type PlayerFilterValues } from "./PlayerFilters";
import PlayerPortrait from "./PlayerPortrait";
import RecommendedPlayers from "./RecommendedPlayers";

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
    <li className={`flex items-center gap-3 px-3 py-2 transition-colors [contain-intrinsic-size:auto_57px] [content-visibility:auto] ${inSquad ? "bg-royal-900/60" : "hover:bg-ink-850"}`}>
      <button type="button" onClick={onDetails} className="flex min-w-0 flex-1 items-center gap-3 text-start" aria-label={`פרטי ${player.name ?? ""}`}>
        <PlayerPortrait src={player.image_url} portrait={player.portrait_url} clubLogo={club?.logo_url} size={40} framed={false} />
        <span className="min-w-0">
          <span className="block truncate font-bold">{player.name ?? "—"}</span>
          <span className="flex items-center gap-1.5 truncate text-xs text-ink-300">
            {club?.name ?? "—"} · {player.position ? POSITION_LABEL[player.position] : "—"}
            {inSquad && <span className="ms-1 font-bold text-spark-hi">· בקבוצה</span>}
          </span>
        </span>
      </button>
      <span className="num w-14 text-center text-lg font-bold">{formatPrice(player.price)}</span>
      <span className="num w-8 text-center text-ink-300" title="נקודות העונה">
        {formatPlayerPoints(player.official_points)}
      </span>
      {/* Every player stays listed; whether the addition is allowed is checked when "+" is pressed. */}
      <button type="button" onClick={onAdd} aria-label={`הוספת ${player.name ?? "השחקן"} לקבוצה`} className="btn btn-primary h-10 min-h-10 w-10 shrink-0 p-0">
        <Icon name="plus" className="h-5 w-5" />
      </button>
    </li>
  );
}

/**
 * Recommendations for the draft as it is now and the clicked slot: one request per panel (per draft and slot), never
 * per render. A failure is an error state; nothing else in the panel depends on it.
 */
function useRecommendations(squad: Squad, target: SlotTarget, players: Player[], squadIds: Set<number>): RecommendationsState {
  const key = recommendationKey(squad, target);
  const [loaded, setLoaded] = useState<{ key: string; res: RecommendationsResponse | null } | null>(null);
  const request = useMemo(() => JSON.parse(key) as ReturnType<typeof recommendationRequest>, [key]); // the request is its key
  useEffect(() => {
    const controller = new AbortController();
    api.recommendations(request, controller.signal).then(
      (res) => setLoaded({ key, res }),
      () => {
        if (!controller.signal.aborted) setLoaded({ key, res: null });
      },
    );
    return () => controller.abort();
  }, [key, request]);
  return useMemo(() => {
    if (loaded?.key !== key) return { status: "loading" };
    return loaded.res === null ? { status: "error" } : recommendationsState(loaded.res, players, squadIds);
  }, [loaded, key, players, squadIds]);
}

/** Player selection for an empty slot. The clicked "+" (`target`) decides starter or bench. */
export default function AddPlayersPanel({
  target,
  squad,
  players,
  teams,
  clubs,
  teamName,
  squadIds,
  onSelect,
  onClose,
}: {
  target: SlotTarget;
  squad: Squad; // the draft as it is now (after any removal), for the recommendations
  players: Player[];
  teams: Team[];
  clubs: Map<number, Team>;
  teamName: (id: number | null) => string;
  squadIds: Set<number>;
  onSelect: (player: Player) => string | null; // returns a Hebrew reason when the addition is not allowed
  onClose: () => void;
}) {
  const [filters, setFilters] = useState<PlayerFilterValues>({ ...EMPTY_FILTERS, position: target.position });
  const [detailsId, setDetailsId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  // The one add action of this panel: the regular list, the details sheet and the recommended cards all use it.
  const tryAdd = (player: Player): string | null => {
    const reason = onSelect(player);
    setError(reason);
    return reason;
  };
  const recommended = useRecommendations(squad, target, players, squadIds);
  useScrollLock(); // the My Team page behind the drawer stays put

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
      <div aria-hidden onClick={onClose} className="anim-fade fixed inset-0 z-40 bg-ink-950/75" />
      <div role="dialog" aria-modal="true" aria-label="הוספת שחקנים" className="anim-drawer fixed inset-y-0 end-0 z-50 flex w-full max-w-lg flex-col border-s border-ink-600 bg-ink-900 shadow-[0_0_60px_rgba(0,0,0,0.6)]">
        <header className="band px-4 pb-3 pt-4">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h2 className="display text-xl">הוספת שחקן</h2>
              <p className="tag mt-1 text-snow-dim">
                {target.kind === "starter" ? "להרכב הפותח" : "לספסל"} · {POSITION_LABEL[target.position]}
              </p>
            </div>
            <button type="button" onClick={onClose} className="btn min-h-9 border border-white/30 px-3 py-1 text-sm hover:bg-royal-700">
              <Icon name="close" className="h-4 w-4" />
              סגירה
            </button>
          </div>
        </header>
        {error && (
          <div role="alert" className="notice notice-error m-4 mb-0 justify-between font-semibold">
            <span className="flex items-start gap-2">
              <Icon name="alert" className="mt-0.5 h-4 w-4 text-foul" />
              {error}
            </span>
            <button type="button" onClick={() => setError(null)} aria-label="סגירת ההודעה" className="text-current hover:text-white">
              <Icon name="close" className="h-4 w-4" />
            </button>
          </div>
        )}

        {
          <>
            {/* One scroll area for recommendations, filters and the list, so the wheel, a trackpad or a finger
                anywhere on it scrolls the panel; `overscroll-contain` keeps its top and bottom from scrolling the
                page. The recommendations row scrolls sideways on its own. */}
            <div data-scroll-area className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
              <RecommendedPlayers state={recommended} clubs={clubs} onChoose={tryAdd} />
              <div className="space-y-2 border-b border-ink-700 p-4">
                <PlayerFilters
                  values={filters}
                  onChange={setFilters}
                  teams={sortedTeams}
                  prices={prices}
                />
                <p className="text-xs font-semibold text-ink-300">
                  <span className="num text-sm text-snow">{results.length}</span> שחקנים · ממוינים לפי מחיר, מהיקר לזול
                </p>
              </div>
              <div>
                {results.length === 0 ? (
                  <div className="px-6 py-12 text-center">
                    <Icon name="search" className="mx-auto h-8 w-8 text-ink-500" />
                    <p className="mt-2 font-semibold">לא נמצאו שחקנים התואמים לסינון</p>
                    <p className="mt-1 text-sm text-ink-300">נסו להרחיב את טווח המחירים או לבחור קבוצה אחרת.</p>
                  </div>
                ) : (
                  <>
                    <div className="sticky top-0 z-10 flex gap-3 border-b border-ink-700 bg-ink-900 px-3 py-1.5 text-xs font-bold text-ink-400">
                      <span className="flex-1">שחקן</span>
                      <span className="w-14 text-center">מחיר</span>
                      <span className="w-8 text-center">נק׳</span>
                      <span className="w-10" />
                    </div>
                    <ul className="divide-y divide-ink-700">
                      {results.map((p) => (
                        <PlayerRow key={p.id} player={p} club={clubs.get(p.team_id)} inSquad={squadIds.has(p.id)} onDetails={() => setDetailsId(p.id)} onAdd={() => void tryAdd(p)} />
                      ))}
                    </ul>
                  </>
                )}
              </div>
            </div>
            <footer className="border-t border-ink-700 px-4 py-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] text-center text-xs text-ink-400">
              השחקן יתווסף לטיוטת הקבוצה בדף זה בלבד. יש לשמור את הקבוצה כדי לשמור את השינויים מקומית.
            </footer>
          </>
        }
      </div>
      {detailsId !== null && (
        <Modal label="פרטי שחקן" onClose={() => setDetailsId(null)} zIndex={70}>
          <PlayerDetails
            playerId={detailsId}
            fallback={detailsPlayer}
            teamName={teamName}
            clubs={clubs}
            actions={
              detailsPlayer && (
                <div className="space-y-2">
                  {error && (
                    <p role="alert" className="notice notice-error font-semibold">
                      <Icon name="alert" className="mt-0.5 h-4 w-4 text-foul" />
                      {error}
                    </p>
                  )}
                  <button type="button" onClick={() => void tryAdd(detailsPlayer)} className="btn btn-primary w-full">
                    <Icon name="plus" className="h-4 w-4" />
                    הוספה {target.kind === "starter" ? "להרכב הפותח" : "לספסל"}
                  </button>
                </div>
              )
            }
          />
        </Modal>
      )}
    </>
  );
}
