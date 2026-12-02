import PlayerPortrait from "@/components/players/PlayerPortrait";
import Icon from "@/components/ui/Icon";
import { formatPoints, shortName } from "@/lib/format";
import type { Player, Team } from "@/lib/types";

export type CaptainRole = "captain" | "vice" | null;

/** Shared width of every squad slot (cards and empty slots), so five fit one row at 375px. */
export const SLOT_WIDTH = "w-[3.85rem] sm:w-[5.5rem] lg:w-[6.5rem]";

const TEXT_SHADOW = "[text-shadow:0_1px_3px_rgba(0,0,0,0.85)]";

/**
 * Pitch and bench card: passport portrait, then the short name and the matchday's points as plain
 * type. No price by design. Captain and vice carry a round marker on the portrait's corner.
 */
export default function PlayerCard({
  player,
  club,
  points,
  role,
  onSelect,
  onRemove,
}: {
  player: Player;
  club: Team | undefined;
  points: number | null; // null = no confirmed points for the displayed matchday
  role: CaptainRole;
  onSelect: (playerId: number) => void;
  onRemove?: (playerId: number) => void; // absent when the squad cannot be edited
}) {
  const roleLabel = role === "captain" ? "קפטן" : role === "vice" ? "סגן קפטן" : null;
  return (
    <div className={`relative ${SLOT_WIDTH} anim-press`}>
      {onRemove && (
        <button
          type="button"
          onClick={() => onRemove(player.id)}
          aria-label={`הסרת ${player.name ?? "השחקן"} מהקבוצה`}
          className="absolute -top-1.5 end-0 z-10 flex h-[1.375rem] w-[1.375rem] items-center justify-center rounded-full bg-ink-950/90 text-snow/85 ring-1 ring-white/20 transition-colors before:absolute before:-inset-2.5 before:content-[''] hover:bg-foul hover:text-white sm:h-6 sm:w-6"
        >
          <Icon name="close" className="h-3 w-3" />
        </button>
      )}
      <button
        type="button"
        onClick={() => onSelect(player.id)}
        className="group flex w-full flex-col items-center text-center"
        aria-label={`${player.name ?? ""}${club?.name ? `, ${club.name}` : ""}${roleLabel ? `, ${roleLabel}` : ""}, ${points === null ? "אין נקודות" : `${points} נקודות`}`}
      >
        <div className="relative w-[80%] transition-transform duration-200 ease-out group-hover:-translate-y-0.5">
          <PlayerPortrait src={player.image_url} portrait={player.portrait_url} clubLogo={club?.logo_url} bare />
          {role && (
            <span
              aria-hidden
              title={roleLabel ?? undefined}
              className={`absolute -top-1.5 -start-1.5 flex h-5 w-5 items-center justify-center rounded-full text-2xs font-extrabold ring-2 ring-ink-950/80 sm:h-6 sm:w-6 sm:text-xs ${
                role === "captain" ? "bg-white text-royal-800" : "bg-royal-600 text-white"
              }`}
            >
              {role === "captain" ? "ק" : "ס"}
            </span>
          )}
        </div>
        <div className={`mt-1 w-full truncate text-2xs font-bold leading-tight text-white sm:text-sm ${TEXT_SHADOW}`}>{shortName(player.name)}</div>
        <div className={`text-base font-extrabold leading-tight text-spark-hi sm:text-lg ${TEXT_SHADOW}`}>
          <span className="num">{formatPoints(points)}</span>
          {points !== null && <span className="ms-0.5 text-2xs font-bold text-snow-dim">נק׳</span>}
        </div>
      </button>
    </div>
  );
}
