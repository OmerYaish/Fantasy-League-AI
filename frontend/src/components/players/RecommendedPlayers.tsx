"use client";

import { useRef } from "react";

import { formatPrice, POSITION_LABEL } from "@/lib/format";
import { chooseOnce, type RecommendationsState } from "@/lib/recommendations";
import type { Player, Team } from "@/lib/types";

import Icon from "@/components/ui/Icon";

import PlayerPortrait from "./PlayerPortrait";

/** Accessible name of a card: who, and what pressing it does (the card carries no model value at all). */
export function cardLabel(player: Player, club: Team | undefined): string {
  const position = player.position ? POSITION_LABEL[player.position] : "עמדה לא ידועה";
  return `הוספת ${player.name ?? "השחקן"} לקבוצה · ${club?.name ?? "קבוצה לא ידועה"} · ${position} · ${formatPrice(player.price)}`;
}

/**
 * One recommended player: the whole card is a single button (no nested controls) that calls the panel's own add
 * action. A second press while the first is being handled is ignored; a rejected addition re-enables the card
 * (the panel shows the reason, as for the regular list).
 */
export function RecommendedCard({ player, club, onChoose }: { player: Player; club: Team | undefined; onChoose: (player: Player) => string | null }) {
  const busy = useRef(false);
  const choose = () => void chooseOnce(busy, onChoose, player);
  return (
    <li className="w-[7.25rem] shrink-0 snap-start">
      <button
        type="button"
        onClick={choose}
        aria-label={cardLabel(player, club)}
        className="group flex w-full flex-col overflow-hidden rounded-[10px] border border-ink-600 bg-ink-850 text-start transition-colors hover:border-spark-hi/70 hover:bg-ink-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-spark-hi"
      >
        <span className="relative block bg-gradient-to-b from-royal-800/60 to-ink-900">
          <PlayerPortrait src={player.image_url} portrait={player.portrait_url} clubLogo={club?.logo_url} framed={false} />
          <span aria-hidden className="absolute bottom-1.5 start-1.5 grid h-7 w-7 place-items-center rounded-full bg-spark text-ink-950 opacity-90 shadow transition-transform group-hover:scale-110">
            <Icon name="plus" className="h-4 w-4" />
          </span>
        </span>
        <span className="block px-2 pb-2 pt-1.5">
          <span className="block truncate text-sm font-bold leading-tight">{player.name ?? "—"}</span>
          <span className="mt-0.5 block truncate text-[11px] text-ink-300">{club?.name ?? "—"}</span>
          <span className="mt-1 flex items-center justify-between gap-1 text-[11px] text-ink-300">
            <span className="truncate">{player.position ? POSITION_LABEL[player.position] : "—"}</span>
            <span className="num shrink-0 text-xs font-bold text-snow">{formatPrice(player.price)}</span>
          </span>
        </span>
      </button>
    </li>
  );
}

/** The "שחקנים מומלצים" strip above the regular list. Every state leaves the list below fully usable. */
export default function RecommendedPlayers({
  state,
  clubs,
  onChoose,
}: {
  state: RecommendationsState;
  clubs: Map<number, Team>;
  onChoose: (player: Player) => string | null;
}) {
  return (
    <section aria-labelledby="recommended-title" aria-busy={state.status === "loading"} className="border-b border-ink-700 px-4 pb-3 pt-3">
      <div className="flex items-baseline justify-between gap-2">
        <h3 id="recommended-title" className="text-sm font-extrabold">שחקנים מומלצים</h3>
        <p className="text-[11px] text-ink-400">מתאימים למקום זה, לתקציב ולמגבלת הקבוצות</p>
      </div>
      {state.status === "loading" ? (
        <ul aria-label="טוען המלצות" className="mt-2 flex gap-2 overflow-hidden">
          {Array.from({ length: 4 }, (_, i) => (
            <li key={i} className="h-[11.5rem] w-[7.25rem] shrink-0 animate-pulse rounded-[10px] bg-ink-850 motion-reduce:animate-none" />
          ))}
        </ul>
      ) : state.status === "error" ? (
        <p className="mt-2 text-xs text-ink-300">ההמלצות אינן זמינות כרגע. אפשר לבחור שחקן מהרשימה שלמטה.</p>
      ) : state.players.length === 0 ? (
        <p className="mt-2 text-xs text-ink-300">אין כרגע שחקנים מומלצים שאפשר להוסיף למקום זה. אפשר לבחור מהרשימה שלמטה.</p>
      ) : (
        <ul className="-mx-4 mt-2 flex snap-x snap-mandatory gap-2 overflow-x-auto overscroll-x-contain px-4 pb-1 [scrollbar-width:thin]">
          {state.players.map((p) => (
            <RecommendedCard key={p.id} player={p} club={clubs.get(p.team_id)} onChoose={onChoose} />
          ))}
        </ul>
      )}
    </section>
  );
}
