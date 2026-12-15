import { POSITION_LABEL, POSITION_LINE_LABEL } from "@/lib/format";
import { pitchLines, type SlotTarget, type Squad, type SquadRules } from "@/lib/lineup";
import type { Player, Team } from "@/lib/types";

import EmptySlot from "./EmptySlot";
import PlayerCard, { type CaptainRole, type CardInteraction, type SquadCardPlayer } from "./PlayerCard";

export type SquadInteraction = { readOnly: true; editable?: never; onSelectPlayer?: never; onRemovePlayer?: never; onAddSlot?: never }
  | { readOnly?: false; editable: boolean; onSelectPlayer: (playerId: number) => void;
      onRemovePlayer: (playerId: number) => void; onAddSlot: (target: SlotTarget) => void };

export type PitchProps<P extends SquadCardPlayer = Player> = {
  squad: Squad;
  players: Map<number, P>;
  clubs: Map<number, Team>;
  pointsFor: (player: P) => number | null;
  rules: SquadRules;
} & SquadInteraction;

export function roleOf(squad: Squad, playerId: number): CaptainRole {
  if (squad.captainId === playerId) return "captain";
  if (squad.viceCaptainId === playerId) return "vice";
  return null;
}

/**
 * Full-pitch markings drawn to regulation proportions (105 × 68 m scaled into the box): touchlines,
 * halfway line, centre circle and spot, both penalty and goal areas with their spots and arcs, corner
 * arcs and the goals. Tilted slightly for depth while the players stay upright.
 */
function Markings() {
  const line = { fill: "none", stroke: "rgba(255,255,255,0.34)", strokeWidth: 1.4, vectorEffect: "non-scaling-stroke" as const, strokeLinecap: "round" as const };
  const spot = "rgba(255,255,255,0.5)";
  return (
    <svg
      viewBox="0 0 100 140"
      preserveAspectRatio="none"
      aria-hidden
      className="pointer-events-none absolute inset-0 h-full w-full [transform:perspective(1000px)_rotateX(8deg)] [transform-origin:50%_100%]"
    >
      <rect x="4" y="4" width="92" height="132" {...line} />
      <line x1="4" y1="70" x2="96" y2="70" {...line} />
      <ellipse cx="50" cy="70" rx="12.4" ry="11.5" {...line} />
      <ellipse cx="50" cy="70" rx="0.8" ry="0.75" fill={spot} />
      {/* top end */}
      <rect x="22.75" y="4" width="54.5" height="21" {...line} />
      <rect x="37.6" y="4" width="24.8" height="7" {...line} />
      <ellipse cx="50" cy="18" rx="0.7" ry="0.65" fill={spot} />
      <path d="M40.6 25 A12.4 11.5 0 0 0 59.4 25" {...line} />
      <rect x="45.05" y="1.6" width="9.9" height="2.4" {...line} />
      {/* bottom end */}
      <rect x="22.75" y="115" width="54.5" height="21" {...line} />
      <rect x="37.6" y="129" width="24.8" height="7" {...line} />
      <ellipse cx="50" cy="122" rx="0.7" ry="0.65" fill={spot} />
      <path d="M40.6 115 A12.4 11.5 0 0 1 59.4 115" {...line} />
      <rect x="45.05" y="136" width="9.9" height="2.4" {...line} />
      {/* corner arcs */}
      <path d="M4 5.4 A1.4 1.4 0 0 0 5.4 4" {...line} />
      <path d="M94.6 4 A1.4 1.4 0 0 0 96 5.4" {...line} />
      <path d="M4 134.6 A1.4 1.4 0 0 1 5.4 136" {...line} />
      <path d="M94.6 136 A1.4 1.4 0 0 1 96 134.6" {...line} />
    </svg>
  );
}

/** Four lines, forwards at the top and the goalkeeper at the bottom; the formation follows the starters. */
export default function Pitch<P extends SquadCardPlayer = Player>(props: PitchProps<P>) {
  const { squad, rules, players, clubs, pointsFor } = props;
  const controls: CardInteraction = props.readOnly ? { readOnly: true }
    : { onSelect: props.onSelectPlayer, onRemove: props.editable ? props.onRemovePlayer : undefined };
  const lines = [...pitchLines(squad, rules)].reverse();
  return (
    <div className="pitch relative overflow-hidden">
      <Markings />
      <div className="relative flex min-h-[30rem] flex-col justify-around gap-3 px-1 py-7 sm:min-h-[40rem] sm:px-6 sm:py-10">
        {lines.map((line) => (
          <div key={line.position} role="group" aria-label={POSITION_LINE_LABEL[line.position]} className="flex flex-nowrap items-start justify-center gap-1 sm:gap-5">
            {line.playerIds.map((id) => {
              const player = players.get(id);
              return player ? (
                <PlayerCard
                  key={id}
                  player={player}
                  club={player.team_id === null ? undefined : clubs.get(player.team_id)}
                  points={pointsFor(player)}
                  role={roleOf(squad, id)}
                  {...controls}
                />
              ) : null;
            })}
            {!props.readOnly && Array.from({ length: line.requiredEmpty }, (_, i) => (
              <EmptySlot key={`req-${i}`} disabled={!props.editable} label={POSITION_LABEL[line.position]} onAdd={() => props.onAddSlot({ kind: "starter", position: line.position })} />
            ))}
            {!props.readOnly && line.canAddMore && (
              <EmptySlot label={POSITION_LABEL[line.position]} disabled={!props.editable} optional onAdd={() => props.onAddSlot({ kind: "starter", position: line.position })} />
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
