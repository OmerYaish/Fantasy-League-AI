// Recommended players for the clicked slot of the Add Player panel ("שחקנים מומלצים"), from
// POST /api/recommendations. The server ranks legal candidates by the selected model's expected points and
// returns them best first; the values themselves are never sent, so nothing here can show them. Choosing a
// recommendation goes through the panel's own add action, exactly like the regular list.

import type { SlotTarget, Squad } from "./lineup";
import { toDto } from "./teamSync";
import type { Player, Position } from "./types";

/** One recommended player as the server sends him: identity and card facts only (no prediction). */
export interface RecommendedPlayerDto {
  player_id: number;
  name: string | null;
  team_id: number;
  club: string | null;
  position: Position | null;
  price: number | null;
}

export interface RecommendationsResponse {
  status: "ok" | "unavailable";
  reason?: string;
  round_id?: number;
  players: RecommendedPlayerDto[];
}

export const MAX_RECOMMENDATIONS = 5;

/** The request body for the draft as it is now (after any removal) and the clicked slot. */
export function recommendationRequest(squad: Squad, target: SlotTarget) {
  return { squad: toDto(squad), slot: { kind: target.kind, position: target.position } };
}

/** A stable key for one request, so a panel asks once per draft and slot, not on every render. */
export function recommendationKey(squad: Squad, target: SlotTarget): string {
  return JSON.stringify(recommendationRequest(squad, target));
}

export type RecommendationsState =
  | { status: "loading" }
  | { status: "error" } // backend or model unavailable: the regular list stays fully usable
  | { status: "ready"; players: Player[] };

/**
 * The cards to show, in the server's order (best first), as the page's own Player objects, so a card hands the
 * add action exactly the object the regular list would. Unknown ids (not in the panel's selectable list), players
 * already in the squad and duplicates are dropped; at most five.
 */
export function recommendedPlayers(res: RecommendationsResponse, players: readonly Player[], squadIds: ReadonlySet<number>): Player[] {
  if (res.status !== "ok") return [];
  const byId = new Map(players.map((p) => [p.id, p]));
  const out: Player[] = [];
  for (const r of res.players) {
    const p = byId.get(r.player_id);
    if (p && !squadIds.has(p.id) && !out.includes(p)) out.push(p);
    if (out.length === MAX_RECOMMENDATIONS) break;
  }
  return out;
}

/** Page state for a response: an unavailable model or data is an error state, never an empty list. */
export function recommendationsState(res: RecommendationsResponse, players: readonly Player[], squadIds: ReadonlySet<number>): RecommendationsState {
  if (res.status !== "ok") return { status: "error" };
  return { status: "ready", players: recommendedPlayers(res, players, squadIds) };
}

/**
 * One press of a recommended card: hands the player to the panel's add action unless a previous press is still
 * being handled. A rejected addition (the action returns its Hebrew reason) frees the card again; an accepted one
 * keeps it blocked (the panel closes). Returns the action's result, or null when the press was ignored.
 */
export function chooseOnce(busy: { current: boolean }, onChoose: (player: Player) => string | null, player: Player): string | null {
  if (busy.current) return null;
  busy.current = true;
  const reason = onChoose(player);
  if (reason !== null) busy.current = false;
  return reason;
}
