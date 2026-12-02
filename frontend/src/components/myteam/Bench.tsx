import { POSITION_LABEL } from "@/lib/format";
import { type SlotTarget, type Squad } from "@/lib/lineup";
import { POSITIONS, type Player, type Team } from "@/lib/types";

import EmptySlot from "./EmptySlot";
import PlayerCard from "./PlayerCard";
import { roleOf } from "./Pitch";

/** The dugout along the pitch's edge: always exactly one substitute per position. */
export default function Bench({
  squad,
  players,
  clubs,
  pointsFor,
  onSelectPlayer,
  onRemovePlayer,
  editable,
  onAddSlot,
}: {
  squad: Squad;
  players: Map<number, Player>;
  clubs: Map<number, Team>;
  pointsFor: (player: Player) => number | null;
  onSelectPlayer: (playerId: number) => void;
  onRemovePlayer: (playerId: number) => void;
  editable: boolean;
  onAddSlot: (target: SlotTarget) => void;
}) {
  return (
    <section aria-labelledby="bench-title" className="relative border-t-2 border-grass-900 bg-ink-850 px-2 pb-5 pt-4 sm:px-6">
      <div className="relative mb-3 flex items-baseline justify-between px-1">
        <h2 id="bench-title" className="text-base font-extrabold">
          ספסל
        </h2>
        <span className="text-xs font-semibold text-ink-300">מחליף אחד לכל עמדה</span>
      </div>
      <div className="relative grid grid-cols-4 justify-items-center gap-1 sm:mx-auto sm:max-w-xl">
        {POSITIONS.map((position) => {
          const id = squad.bench[position];
          const player = id === null ? undefined : players.get(id);
          return (
            <div key={position} className="flex flex-col items-center gap-1.5">
              <span className="text-2xs font-bold text-ink-300">{POSITION_LABEL[position]}</span>
              {player ? (
                <PlayerCard
                  player={player}
                  club={clubs.get(player.team_id)}
                  points={pointsFor(player)}
                  role={roleOf(squad, player.id)}
                  onSelect={onSelectPlayer}
                  onRemove={editable ? onRemovePlayer : undefined}
                />
              ) : (
                <EmptySlot label={POSITION_LABEL[position]} showLabel={false} disabled={!editable} onAdd={() => onAddSlot({ kind: "bench", position })} />
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}
