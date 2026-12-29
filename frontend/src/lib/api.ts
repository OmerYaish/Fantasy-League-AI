import type { MatchdayResultsResponse } from "./matchdayResults";
import type { OfficialRoundDetail, OfficialRoundsResponse } from "./officialPoints";
import type { RoundPointsResponse } from "./pitchPoints";
import type { RecommendationsResponse } from "./recommendations";
import type { SquadWindowDto } from "./transferWindow";
import type { Fixture, MatchDetail, Player, PlayerDetail, Position, Season, Team } from "./types";

// Same origin: next.config.ts proxies /api/* to FastAPI, so cookies and Origin checks just work.
export const API_BASE_URL = "";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number | null,
  ) {
    super(message);
  }
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, { signal });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new ApiError("השרת אינו זמין", null);
  }
  if (!res.ok) {
    // 503 = the backend is up but has no synchronized data or no database.
    throw new ApiError(res.status === 503 ? "הנתונים אינם זמינים כרגע" : `שגיאת שרת (${res.status})`, res.status);
  }
  return (await res.json()) as T;
}

// --- the signed-in user's squad (same-origin session cookie; never an owner id from the client) ----------

/** Canonical saved squad, as stored by the server: ids only, keyed by line and bench position. */
export interface SquadDto {
  starters: Record<Position, number[]>;
  bench: Record<Position, number | null>;
  captain_id: number | null;
  vice_captain_id: number | null;
}

export interface SavedTeamDto {
  name: string | null;
  squad: SquadDto;
  version: number;
  formation: string | null;
  created_at: string;
  updated_at: string;
  unavailable_player_ids: number[];
  /** Saved players Sport5's team builder no longer offers: kept in the squad, but cannot be added again. */
  unselectable_player_ids?: number[];
}

/** The approved Sport5 selection behind the player list. It never expires; while it is missing or invalid
 * (`available: false`, with `error`) no player can be newly added. `captured_at` is informational only. */
export interface SelectionMetaDto {
  available: boolean;
  error: string | null;
  round_id: number | null;
  captured_at: string | null;
}

/** The user's last locked squad (the transfer baseline), as the server reports it. */
export interface TransferBaselineDto {
  round_id: number;
  round_index: number | null;
  locked_at: string;
  squad: SquadDto;
}

/** Server-counted transfers of the saved squad against the last locked squad. */
export interface TransfersDto {
  // initial: no locked squad yet, unlimited until the first lock; stage_transition: a Sport5 stage boundary
  // verified on the server, unlimited for this window; transfers: Sport5's per-matchday allowance.
  mode: "initial" | "transfers" | "stage_transition";
  free_per_matchday: number | null; // Sport5's season value; null when the feed did not provide it
  limit: number | null;
  rules_unavailable?: boolean; // the allowance cannot be verified: the server refuses transfers
  stage_verified?: boolean; // false: per-matchday allowance applied, but this window's Sport5 stage rules are unconfirmed
  used: number;
  remaining: number | null;
  players_in: number[];
  players_out: number[];
  baseline: TransferBaselineDto | null;
}

export interface TeamResponse {
  season_id: number;
  team: SavedTeamDto | null;
  window: SquadWindowDto;
  transfers: TransfersDto;
  selection?: SelectionMetaDto;
}

export type TeamSaveDto = { squad: SquadDto } & (
  { expected_version: null; name: string } | { expected_version: number; name?: never }
);

export interface WindowResponse {
  season_id: number;
  server_time: string;
  window: SquadWindowDto;
}

export interface SquadIssueDto {
  code: string;
  message: string;
}

export type TeamErrorKind = "unauthenticated" | "forbidden" | "conflict" | "invalid" | "locked" | "unavailable" | "network" | "server";

/** A failed team request with what the page needs to react: a Hebrew message plus any server details. */
export class TeamApiError extends Error {
  constructor(
    readonly kind: TeamErrorKind,
    message: string,
    readonly status: number | null,
    readonly details: { code?: string; issues?: SquadIssueDto[]; current?: SavedTeamDto | null; window?: SquadWindowDto; transfers?: TransfersDto } = {},
  ) {
    super(message);
  }
}

const GENERIC: Record<TeamErrorKind, string> = {
  unauthenticated: "פג תוקף ההתחברות. התחברו מחדש כדי לשמור את הקבוצה.",
  forbidden: "הבקשה נחסמה מטעמי אבטחה. רעננו את הדף ונסו שוב.",
  conflict: "הקבוצה עודכנה בינתיים בחלון או במכשיר אחר.",
  invalid: "הקבוצה אינה עומדת בחוקי המשחק.",
  locked: "הקבוצה נעולה לעריכה כרגע.",
  unavailable: "השרת אינו זמין כרגע. הטיוטה נשמרה בדף; נסו שוב בעוד רגע.",
  network: "אין חיבור לשרת. הטיוטה נשמרה בדף; נסו שוב כשהחיבור יחזור.",
  server: "אירעה שגיאה בשרת. הטיוטה נשמרה בדף; נסו שוב.",
};

function kindFor(status: number): TeamErrorKind {
  if (status === 401) return "unauthenticated";
  if (status === 403) return "forbidden";
  if (status === 409) return "conflict";
  if (status === 422) return "invalid";
  if (status === 423) return "locked";
  if (status === 503) return "unavailable";
  return "server";
}

type Fetch = (input: string, init?: RequestInit) => Promise<Response>;

async function teamRequest<T>(path: string, init: RequestInit, fetchImpl: Fetch): Promise<T> {
  let res: Response;
  try {
    res = await fetchImpl(`${API_BASE_URL}${path}`, { credentials: "same-origin", cache: "no-store", ...init });
  } catch (err) {
    if (init.signal?.aborted) throw err;
    throw new TeamApiError("network", GENERIC.network, null);
  }
  if (res.ok) return (await res.json()) as T;
  const kind = kindFor(res.status);
  let detail: { code?: unknown; message?: unknown; issues?: SquadIssueDto[]; current?: SavedTeamDto | null; window?: SquadWindowDto; transfers?: TransfersDto } = {};
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (body.detail && typeof body.detail === "object" && !Array.isArray(body.detail)) detail = body.detail as typeof detail;
  } catch {
    // no JSON body: the generic message stands
  }
  // Server messages are shown only for our own structured errors (Hebrew), never raw framework errors.
  const message = typeof detail.message === "string" && detail.message ? detail.message : GENERIC[kind];
  const code = typeof detail.code === "string" ? detail.code : undefined;
  throw new TeamApiError(kind, message, res.status, { code, issues: detail.issues, current: detail.current, window: detail.window, transfers: detail.transfers });
}

export const teamApi = {
  window: (signal?: AbortSignal, fetchImpl: Fetch = fetch) => teamRequest<WindowResponse>("/api/transfer-window", { signal }, fetchImpl),
  load: (signal?: AbortSignal, fetchImpl: Fetch = fetch) => teamRequest<TeamResponse>("/api/me/team", { signal }, fetchImpl),
  /** The signed-in user's own matchday results (never another user's; no id is sent). */
  results: (signal?: AbortSignal, fetchImpl: Fetch = fetch) => teamRequest<MatchdayResultsResponse>("/api/me/results", { signal }, fetchImpl),
  save: (body: TeamSaveDto, fetchImpl: Fetch = fetch, signal?: AbortSignal) =>
    teamRequest<TeamResponse>("/api/me/team", { method: "PUT", signal, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, fetchImpl),
  setName: (name: string, fetchImpl: Fetch = fetch, signal?: AbortSignal) =>
    teamRequest<{ season_id: number; name: string }>("/api/me/team/name",
      { method: "PUT", signal, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) }, fetchImpl),
};

export const api = {
  season: (signal?: AbortSignal) => getJson<Season>("/api/seasons/current", signal),
  teams: (signal?: AbortSignal) => getJson<Team[]>("/api/teams", signal),
  fixtures: (signal?: AbortSignal) => getJson<Fixture[]>("/api/fixtures", signal),
  players: (signal?: AbortSignal) => getJson<Player[]>("/api/players", signal),
  /** Every stored pool player, each marked `selectable` by Sport5's team builder, so saved squads render; only
   * selectable ones are offered for adding. Carries no statistics: those load per player (`player`). */
  squadPlayers: (signal?: AbortSignal) => getJson<Player[]>("/api/squad-players", signal),
  player: (id: number, signal?: AbortSignal) => getJson<PlayerDetail>(`/api/players/${id}`, signal),
  match: (id: number, signal?: AbortSignal) => getJson<MatchDetail>(`/api/fixtures/${id}`, signal),
  /** Official Sport5 points per captured matchday, and one matchday's statistics (Step 17E.2). */
  playerRounds: (id: number, signal?: AbortSignal) => getJson<OfficialRoundsResponse>(`/api/players/${id}/rounds`, signal),
  playerRound: (id: number, roundId: number, signal?: AbortSignal) =>
    getJson<OfficialRoundDetail>(`/api/players/${id}/rounds/${roundId}`, signal),
  /** One matchday's official points for a squad's players, in one request (the My Team pitch). */
  roundPoints: (roundId: number, playerIds: readonly number[], signal?: AbortSignal) =>
    getJson<RoundPointsResponse>(`/api/rounds/${roundId}/points?player_ids=${playerIds.join(",")}`, signal),
  /** Recommended players for the clicked slot of the current draft (read-only; ranked server-side, no values). */
  recommendations: async (body: unknown, signal?: AbortSignal): Promise<RecommendationsResponse> => {
    let res: Response;
    try {
      res = await fetch(`${API_BASE_URL}/api/recommendations`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal,
      });
    } catch (err) {
      if (signal?.aborted) throw err;
      throw new ApiError("השרת אינו זמין", null);
    }
    if (!res.ok) throw new ApiError(`שגיאת שרת (${res.status})`, res.status);
    return (await res.json()) as RecommendationsResponse;
  },
};
