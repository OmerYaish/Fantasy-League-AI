import { POSITION_LABEL } from "@/lib/format";
import { type SlotTarget, type Squad } from "@/lib/lineup";
import { POSITIONS, type Player, type Team } from "@/lib/types";

import EmptySlot from "./EmptySlot";
import PlayerCard from "./PlayerCard";
import { roleOf } from "./Pitch";

/** Four substitutes: always exactly one slot per position. */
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
    <section aria-labelledby="bench-title" className="panel rounded-3xl px-3 pb-4 pt-3">
      <div className="mb-3 flex items-center justify-between">
        <h2 id="bench-title" className="text-sm font-bold">
          ספסל המחליפים
        </h2>
        <span className="text-[11px] text-slate-400">מחליף אחד לכל עמדה</span>
      </div>
      <div className="grid grid-cols-4 justify-items-center gap-1 rounded-2xl bg-gradient-to-b from-pitch-800/60 to-pitch-900/60 py-3 ring-1 ring-white/5">
        {POSITIONS.map((position) => {
          const id = squad.bench[position];
          const player = id === null ? undefined : players.get(id);
          return (
            <div key={position} className="flex flex-col items-center gap-1.5">
              <span className="rounded-full bg-black/30 px-2 text-[10px] font-semibold text-slate-300">{POSITION_LABEL[position]}</span>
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
                <EmptySlot label={POSITION_LABEL[position]} disabled={!editable} onAdd={() => onAddSlot({ kind: "bench", position })} />
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}
