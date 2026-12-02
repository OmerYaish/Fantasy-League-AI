import Icon from "@/components/ui/Icon";
import { shortName } from "@/lib/format";
import type { Squad } from "@/lib/lineup";
import { benchPositionOf, isStarter } from "@/lib/squad";
import type { Player } from "@/lib/types";

export type SquadAction =
  | { kind: "captain" | "vice" | "toBench" | "toStarters" | "remove"; playerId: number }
  | { kind: "swap"; benchId: number; starterId: number };

/** Squad actions for one player in the details panel. Nothing is sent to the server. */
export default function SquadActions({
  squad,
  player,
  players,
  locked,
  onAction,
}: {
  squad: Squad;
  player: Player;
  players: Map<number, Player>;
  locked: boolean;
  onAction: (action: SquadAction) => void;
}) {
  const starter = isStarter(squad, player.id);
  const benchPosition = benchPositionOf(squad, player.id);
  if (!starter && benchPosition === null) return null; // not in the squad: nothing to manage
  const swapCandidates = benchPosition ? squad.starters[benchPosition] : [];
  const isCaptain = squad.captainId === player.id;
  const isVice = squad.viceCaptainId === player.id;

  return (
    <div className="space-y-4">
      {starter && (
        <div className="grid grid-cols-2 gap-2">
          <button type="button" disabled={locked || isCaptain} onClick={() => onAction({ kind: "captain", playerId: player.id })} className={`btn ${isCaptain ? "btn-ghost text-spark" : "btn-primary"}`}>
            {isCaptain && <Icon name="check" className="h-4 w-4" />}
            {isCaptain ? "קפטן" : "מינוי לקפטן"}
          </button>
          <button type="button" disabled={locked || isVice} onClick={() => onAction({ kind: "vice", playerId: player.id })} className="btn btn-ghost">
            {isVice && <Icon name="check" className="h-4 w-4" />}
            {isVice ? "סגן קפטן" : "מינוי לסגן קפטן"}
          </button>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {starter && (
          <button type="button" disabled={locked} onClick={() => onAction({ kind: "toBench", playerId: player.id })} className="btn btn-ghost flex-1">
            העברה לספסל
          </button>
        )}
        {benchPosition && (
          <button type="button" disabled={locked} onClick={() => onAction({ kind: "toStarters", playerId: player.id })} className="btn btn-ghost flex-1">
            העלאה להרכב הפותח
          </button>
        )}
        <button type="button" disabled={locked} onClick={() => onAction({ kind: "remove", playerId: player.id })} className="btn btn-danger flex-1">
          <Icon name="close" className="h-4 w-4" />
          הסרה מהקבוצה
        </button>
      </div>
      {benchPosition && swapCandidates.length > 0 && (
        <div>
          <p className="mb-2 text-sm font-semibold text-ink-300">החלפה עם שחקן מההרכב באותה עמדה:</p>
          <div className="flex flex-wrap gap-2">
            {swapCandidates.map((id) => (
              <button key={id} type="button" disabled={locked} onClick={() => onAction({ kind: "swap", benchId: player.id, starterId: id })} className="btn btn-ghost min-h-10 px-3 text-sm">
                <Icon name="swap" className="h-4 w-4 text-ink-300" />
                {shortName(players.get(id)?.name ?? null)}
              </button>
            ))}
          </div>
        </div>
      )}
      <p className="text-xs text-ink-400">מעבר בין ההרכב לספסל אינו נחשב העברה.</p>
    </div>
  );
}
