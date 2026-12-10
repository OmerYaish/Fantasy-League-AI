// Points under each player card on the My Team pitch and bench (GET /api/rounds/{round_id}/points).
//
// Which matchday: the server's squad window decides (lib/transferWindow.ts). Until the next matchday's
// lock the cards show the last locked matchday; from the lock instant (closes_at) they show the newly
// locked one. Points never fall back to an earlier matchday.
//
// What each card shows: Sport5's official points for that matchday as captured by the backend (the same
// official_round_points records team scoring uses). A player without reported points shows 0 — a display
// choice for these cards only. The data keeps "not reported" apart from a reported 0 (`points_reported`),
// and player details, the API and team scoring still treat a missing value as missing, never as zero.
//
// The captain's card shows his contribution to the team: his official points doubled (negative points
// included). Who is doubled is team scoring's decision (backend/app/services/team_scoring.py), never a rule
// of this page's own: a stored, complete result for the shown matchday names its effective captain, and that
// player alone is doubled. Before a matchday has such a result (it is in progress or awaiting scoring), the
// cards follow the same decision from the official records captured so far — the captain if he played;
// the vice-captain if the captain did not play and the vice-captain did; nobody while that is not known.
// Every other card, the bench included, shows plain official points, and player details stay raw.

import type { MatchdayResultDto } from "./matchdayResults";
import type { OfficialRoundSummary } from "./officialPoints";
import type { SquadWindowDto } from "./transferWindow";

/** One player's row of GET /api/rounds/{round_id}/points. */
export type RoundPointDto = OfficialRoundSummary & { player_id: number };

export interface RoundPointsResponse {
  season_id: number;
  round_id: number;
  players: RoundPointDto[]; // only captured players; anyone absent has no official record yet
}

/** Points for one matchday as loaded on the page. */
export type RoundPointsState =
  | { status: "loading" }
  | { status: "error" }
  | { status: "ready"; requested: ReadonlySet<number>; byPlayer: ReadonlyMap<number, RoundPointDto> };

function ms(value: string | null | undefined): number | null {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? null : parsed;
}

/**
 * The matchday whose points the cards show at `nowMs`, from the server's window:
 * - window open, before its closing time: the last locked matchday (null before the season's first lock);
 * - at or after the closing time (the next matchday's lock), even before the server is asked again: that
 *   matchday — so the switch happens at the exact boundary, without a reload;
 * - locked (in progress or awaiting reopening) or season over: the locked matchday.
 * `fallback` is used only when the window is unknown (null): the latest matchday with a finished match.
 */
export function pitchRoundId(window: SquadWindowDto | null | undefined, nowMs: number, fallback: number | null): number | null {
  if (window === undefined) return null; // still loading: no matchday yet
  if (window === null || window.state === "unavailable") return fallback;
  if (window.state === "open") {
    const closesAt = ms(window.closes_at);
    if (closesAt !== null && nowMs >= closesAt && window.next_matchday) return window.next_matchday.round_id;
    return window.locked_matchday?.round_id ?? null;
  }
  return window.locked_matchday?.round_id ?? fallback;
}

/** The next time the shown matchday can change on its own (the open window's closing time), if any. */
export function pitchSwitchAtMs(window: SquadWindowDto | null | undefined): number | null {
  return window?.state === "open" && window.next_matchday ? ms(window.closes_at) : null;
}

/**
 * Rounds worth loading now: the shown one, plus — while the window is open — the matchday that locks
 * next, so its (usually empty) points are already in hand at the lock instant and the cards switch to 0
 * immediately instead of waiting for a request.
 */
export function roundsToLoad(window: SquadWindowDto | null | undefined, shown: number | null): number[] {
  const upcoming = window?.state === "open" ? window.next_matchday?.round_id ?? null : null;
  return [...new Set([shown, upcoming].filter((r): r is number => r !== null))];
}

/**
 * The value a pitch or bench card shows. Reported points (positive, zero or negative) as Sport5 sent them;
 * any player without reported points shows 0. null only when there is no matchday to show, its points
 * could not be loaded, or this player was not part of the request yet (shown as "—": unknown, not zero).
 */
export function pitchPoints(state: RoundPointsState | undefined, playerId: number): number | null {
  if (!state || state.status !== "ready" || !state.requested.has(playerId)) return null;
  const points = state.byPlayer.get(playerId)?.points;
  return typeof points === "number" ? points : 0;
}

/** A loaded response as page state, remembering which players were asked for. */
export function readyState(requested: readonly number[], res: RoundPointsResponse): RoundPointsState {
  return { status: "ready", requested: new Set(requested), byPlayer: new Map(res.players.map((p) => [p.player_id, p])) };
}

/** The captaincy of the squad on the pitch, for the matchday the cards show. */
export interface ShownCaptaincy {
  captainId: number | null;
  viceCaptainId: number | null;
  /** Whether the squad on the pitch is the one locked for the shown matchday (not a later draft). */
  isShownSquad: boolean;
}

/**
 * Whose card is doubled for the shown matchday, or null for nobody.
 * 1. A stored result for that matchday with a total (provisional or final): its effective captain, as team
 *    scoring decided it from the squad locked for that matchday, whatever the draft on the pitch is now.
 * 2. Otherwise (no result yet, or an incomplete one), only when the pitch shows that matchday's locked squad:
 *    the captain if his official record says he played; the vice-captain if the captain's says he did not
 *    play and the vice-captain's says he played. Missing records or unknown participation decide nothing.
 */
export function effectiveCaptainId(
  state: RoundPointsState | undefined,
  roundId: number | null,
  results: readonly MatchdayResultDto[] | null,
  squad: ShownCaptaincy,
): number | null {
  if (roundId === null) return null;
  const stored = results?.find((r) => r.round_id === roundId);
  if (stored && stored.status !== "incomplete" && stored.effective_captain_id !== undefined) return stored.effective_captain_id;
  if (!squad.isShownSquad || !state || state.status !== "ready") return null;
  const participation = (id: number | null) => (id === null ? undefined : state.byPlayer.get(id)?.participation);
  const captain = participation(squad.captainId);
  if (captain === "played") return squad.captainId;
  if (captain === "did_not_play" && participation(squad.viceCaptainId) === "played") return squad.viceCaptainId;
  return null;
}

/** Whether the pitch's squad is the one locked for the matchday the cards show (see pitchRoundId). */
export function draftIsShownSquad(window: SquadWindowDto | null | undefined, nowMs: number): boolean {
  if (!window || window.state === "unavailable") return false;
  if (window.state === "open") {
    const closesAt = ms(window.closes_at);
    return closesAt !== null && nowMs >= closesAt && !!window.next_matchday;
  }
  return true; // locked or season over: the squad cannot have changed since the shown matchday locked
}

/** A card's value: the player's points (pitchPoints), doubled for the effective captain. */
export function cardPoints(state: RoundPointsState | undefined, playerId: number, effectiveCaptain: number | null): number | null {
  const points = pitchPoints(state, playerId);
  return points !== null && playerId === effectiveCaptain ? points * 2 : points;
}
