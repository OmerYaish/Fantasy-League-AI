import PlayerPortrait from "@/components/players/PlayerPortrait";
import { formatPoints, shortName } from "@/lib/format";
import type { Player, Team } from "@/lib/types";

export type CaptainRole = "captain" | "vice" | null;

/** Pitch and bench card: portrait with club badge, short name and matchday points. No price by design. */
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
  return (
    <div className="relative">
      {onRemove && (
        <button
          type="button"
          onClick={() => onRemove(player.id)}
          aria-label={`הסרת ${player.name ?? "השחקן"} מהקבוצה`}
          className="absolute -top-1.5 -start-0.5 z-10 flex h-5 w-5 items-center justify-center rounded-full bg-rose-500 text-[11px] font-bold leading-none text-white shadow ring-2 ring-navy-950 hover:bg-rose-400 sm:start-1"
        >
          ✕
        </button>
      )}
    <button
      type="button"
      onClick={() => onSelect(player.id)}
      className="group relative flex w-[3.75rem] flex-col items-center rounded-xl text-center transition-transform hover:-translate-y-0.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-royal-400 sm:w-[5.25rem]"
      aria-label={`${player.name ?? ""}${club?.name ? `, ${club.name}` : ""}`}
    >
      <div className="relative drop-shadow-[0_6px_10px_rgba(0,0,0,0.45)]">
        <PlayerPortrait src={player.image_url} clubLogo={club?.logo_url} size={48} />
        {role && (
          <span
            className="absolute -top-1.5 -end-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-gold text-[10px] font-extrabold text-navy-950 ring-2 ring-navy-950"
            title={role === "captain" ? "קפטן" : "סגן קפטן"}
          >
            {role === "captain" ? "ק" : "ס"}
          </span>
        )}
      </div>
      <div className="mt-1 w-full overflow-hidden rounded-lg shadow-md ring-1 ring-black/30">
        <div className="truncate bg-navy-950/90 px-1 py-0.5 text-[11px] font-semibold leading-tight text-white sm:text-xs">
          {shortName(player.name)}
        </div>
        <div className="num bg-gradient-to-b from-royal-500 to-royal-600 py-px text-[11px] font-extrabold text-white sm:text-xs">
          {formatPoints(points)}
        </div>
      </div>
    </button>
    </div>
  );
}
