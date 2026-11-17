import { POSITION_LABEL, POSITION_LINE_LABEL } from "@/lib/format";
import { pitchLines, type SlotTarget, type Squad, type SquadRules } from "@/lib/lineup";
import type { Player, Team } from "@/lib/types";

import EmptySlot from "./EmptySlot";
import PlayerCard, { type CaptainRole } from "./PlayerCard";

export interface PitchProps {
  squad: Squad;
  players: Map<number, Player>;
  clubs: Map<number, Team>;
  pointsFor: (player: Player) => number | null;
  rules: SquadRules;
  onSelectPlayer: (playerId: number) => void;
  onRemovePlayer: (playerId: number) => void;
  editable: boolean;
  onAddSlot: (target: SlotTarget) => void;
}

export function roleOf(squad: Squad, playerId: number): CaptainRole {
  if (squad.captainId === playerId) return "captain";
  if (squad.viceCaptainId === playerId) return "vice";
  return null;
}

/** Full-pitch markings; the layer is tilted slightly for depth while the players stay upright. */
function Markings() {
  const line = { fill: "none", stroke: "rgba(255,255,255,0.28)", strokeWidth: 0.5, vectorEffect: "non-scaling-stroke" as const };
  return (
    <svg
      viewBox="0 0 100 140"
      preserveAspectRatio="none"
      aria-hidden
      className="pointer-events-none absolute inset-0 h-full w-full [transform:perspective(900px)_rotateX(10deg)] [transform-origin:50%_100%]"
    >
      <rect x="4" y="3" width="92" height="134" rx="1" {...line} strokeWidth={1.5} />
      <line x1="4" y1="70" x2="96" y2="70" {...line} strokeWidth={1.5} />
      <ellipse cx="50" cy="70" rx="13" ry="9.5" {...line} strokeWidth={1.5} />
      <circle cx="50" cy="70" r="0.8" fill="rgba(255,255,255,0.4)" />
      <rect x="25" y="3" width="50" height="20" {...line} strokeWidth={1.5} />
      <rect x="38" y="3" width="24" height="7" {...line} strokeWidth={1.5} />
      <rect x="25" y="117" width="50" height="20" {...line} strokeWidth={1.5} />
      <rect x="38" y="130" width="24" height="7" {...line} strokeWidth={1.5} />
      <path d="M40 23 A12 7 0 0 0 60 23" {...line} strokeWidth={1.5} />
      <path d="M40 117 A12 7 0 0 1 60 117" {...line} strokeWidth={1.5} />
    </svg>
  );
}

/** Four lines, forwards at the top and the goalkeeper at the bottom; the formation follows the starters. */
export default function Pitch({ squad, rules, players, clubs, pointsFor, editable, onSelectPlayer, onRemovePlayer, onAddSlot }: PitchProps) {
  const lines = [...pitchLines(squad, rules)].reverse();
  return (
    <div className="pitch relative overflow-hidden rounded-3xl shadow-2xl shadow-black/50 ring-1 ring-white/10">
      <Markings />
      <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_center,transparent_55%,rgba(0,0,0,0.35))]" />
      <div className="relative flex min-h-[28rem] flex-col justify-around gap-3 px-1 py-6 sm:min-h-[36rem] sm:px-6 sm:py-8">
        {lines.map((line) => (
          <div
            key={line.position}
            role="group"
            aria-label={POSITION_LINE_LABEL[line.position]}
            className="flex flex-nowrap items-start justify-center gap-0.5 sm:gap-4"
          >
            {line.playerIds.map((id) => {
              const player = players.get(id);
              return player ? (
                <PlayerCard
                  key={id}
                  player={player}
                  club={clubs.get(player.team_id)}
                  points={pointsFor(player)}
                  role={roleOf(squad, id)}
                  onSelect={onSelectPlayer}
                  onRemove={editable ? onRemovePlayer : undefined}
                />
              ) : null;
            })}
            {Array.from({ length: line.requiredEmpty }, (_, i) => (
              <EmptySlot key={`req-${i}`} disabled={!editable} label={POSITION_LABEL[line.position]} onAdd={() => onAddSlot({ kind: "starter", position: line.position })} />
            ))}
            {line.canAddMore && (
              <EmptySlot label={POSITION_LABEL[line.position]} disabled={!editable} optional onAdd={() => onAddSlot({ kind: "starter", position: line.position })} />
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
