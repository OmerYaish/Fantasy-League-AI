import { shortName } from "@/lib/format";
import type { Squad } from "@/lib/lineup";
import { benchPositionOf, isStarter } from "@/lib/squad";
import type { Player } from "@/lib/types";

export type SquadAction =
  | { kind: "captain" | "vice" | "toBench" | "toStarters" | "remove"; playerId: number }
  | { kind: "swap"; benchId: number; starterId: number };

const button =
  "rounded-xl px-3 py-2 text-sm font-semibold ring-1 transition-colors disabled:cursor-not-allowed disabled:opacity-40";
const neutral = `${button} bg-white/5 ring-white/10 hover:bg-white/10`;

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

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        {starter && (
          <>
            <button
              type="button"
              disabled={locked || squad.captainId === player.id}
              onClick={() => onAction({ kind: "captain", playerId: player.id })}
              className={`${button} bg-gold/15 text-gold ring-gold/30 hover:bg-gold/25`}
            >
              {squad.captainId === player.id ? "קפטן ✓" : "מינוי לקפטן"}
            </button>
            <button
              type="button"
              disabled={locked || squad.viceCaptainId === player.id}
              onClick={() => onAction({ kind: "vice", playerId: player.id })}
              className={neutral}
            >
              {squad.viceCaptainId === player.id ? "סגן קפטן ✓" : "מינוי לסגן קפטן"}
            </button>
            <button type="button" disabled={locked} onClick={() => onAction({ kind: "toBench", playerId: player.id })} className={neutral}>
              העברה לספסל
            </button>
          </>
        )}
        {benchPosition && (
          <button type="button" disabled={locked} onClick={() => onAction({ kind: "toStarters", playerId: player.id })} className={neutral}>
            העלאה להרכב הפותח
          </button>
        )}
        <button
          type="button"
          disabled={locked}
          onClick={() => onAction({ kind: "remove", playerId: player.id })}
          className={`${button} bg-rose-500/10 text-rose-300 ring-rose-400/30 hover:bg-rose-500/20`}
        >
          הסרה מהקבוצה
        </button>
      </div>
      {benchPosition && swapCandidates.length > 0 && (
        <div>
          <p className="mb-1.5 text-xs text-slate-400">החלפה עם שחקן מההרכב באותה עמדה:</p>
          <div className="flex flex-wrap gap-1.5">
            {swapCandidates.map((id) => (
              <button
                key={id}
                type="button"
                disabled={locked}
                onClick={() => onAction({ kind: "swap", benchId: player.id, starterId: id })}
                className={`${neutral} py-1.5 text-xs`}
              >
                ⇅ {shortName(players.get(id)?.name ?? null)}
              </button>
            ))}
          </div>
        </div>
      )}
      <p className="text-[11px] text-slate-500">מעבר בין ההרכב לספסל אינו נחשב העברה.</p>
    </div>
  );
}
