import { normalizeInviteCode, normalizeText } from "./leagues";
import type { Position, Team } from "./types";

export interface PrivateLeague {
  id: string;
  season_id: number;
  name: string;
  description: string | null;
  type: "private";
  status: "active" | "closed";
  participant_count: number;
  is_admin: boolean;
  invite_code?: string;
}

export interface LeagueMember {
  member_id: string;
  manager_name: string | null;
  team_name: string | null;
  is_admin: boolean;
  is_current_user: boolean;
}

export interface LeagueDetailsDto {
  league: PrivateLeague;
  members: LeagueMember[];
}

export type RoundScoreState = "scored" | "not_entered" | "upcoming" | "in_progress" | "awaiting_score" | "incomplete" | "unavailable";
export interface LeagueRoundScore {
  round_id: number;
  round_index: number | null;
  state: RoundScoreState;
  points: number | null;
}
export interface LeagueStanding {
  member_id: string;
  team_name: string | null;
  manager_name: string | null;
  is_current_user: boolean;
  total_points: number | null;
  known_total: number | null;
  score_state: "complete" | "partial" | "unavailable" | "pending" | "not_scored";
  points: number | null;
  rank: number | null;
  tied: boolean;
  coverage: { verified: boolean; counted_rounds: number; awaiting_round_ids: number[]; incomplete_round_ids: number[]; unavailable_round_ids: number[] };
  rounds: LeagueRoundScore[];
}
export interface LeagueStandingsDto {
  league_id: string;
  season_id: number;
  round_id: number | null;
  server_time: string;
  schedule_verified: boolean;
  coverage_verified: boolean;
  available_rounds: { round_id: number; round_index: number | null; locked_at: string }[];
  entries: LeagueStanding[];
}

export interface LeagueSquadPlayer {
  id: number;
  name: string | null;
  team_id: number | null;
  image_url: string | null;
  portrait_url: string | null;
  metadata_available: boolean;
}
export interface LeagueSquadDto {
  league_id: string;
  member_id: string;
  season_id: number;
  round_id: number;
  round_index: number | null;
  server_time: string;
  locked_at: string;
  carried_from_round_id: number | null;
  team_name: string | null;
  manager_name: string | null;
  is_current_user: boolean;
  formation: string;
  squad: {
    starters: Record<Position, number[]>;
    bench: Record<Position, number | null>;
    captain_id: number;
    vice_captain_id: number;
  };
  players: LeagueSquadPlayer[];
  clubs: Team[];
  result: {
    state: "scored" | "incomplete" | "unavailable" | "not_scored";
    total_points: number | null;
    players: { player_id: number; official_points: number | null; contribution: number | null }[];
  };
}

export class LeagueApiError extends Error {
  constructor(message: string, readonly status: number | null, readonly code: string | null = null) {
    super(message);
  }
}

type Fetch = (input: string, init?: RequestInit) => Promise<Response>;

/** Same-origin cookies and CSRF Origin checks remain owned by the browser and backend. */
export function leagueClient(fetchImpl: Fetch = fetch) {
  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    let response: Response;
    try {
      response = await fetchImpl(`/api${path}`, { ...init, credentials: "same-origin", cache: "no-store" });
    } catch (error) {
      if (init.signal?.aborted) throw error;
      throw new LeagueApiError("לא ניתן להתחבר לשרת. נסו שוב.", null);
    }
    if (!response.ok) {
      const body: unknown = await response.json().catch(() => null);
      const detail = typeof body === "object" && body !== null && "detail" in body ? body.detail : null;
      const code = typeof detail === "object" && detail !== null && "code" in detail && typeof detail.code === "string" ? detail.code : null;
      const message = typeof detail === "object" && detail !== null && "message" in detail && typeof detail.message === "string" ? detail.message : null;
      throw new LeagueApiError(message ?? (response.status === 401 ? "יש להתחבר מחדש כדי להמשיך." : response.status === 422 ? "בדקו את הפרטים שהזנתם." : "הבקשה לא הושלמה. נסו שוב."), response.status, code);
    }
    if (response.status === 204) return undefined as T;
    try {
      return await response.json() as T;
    } catch {
      throw new LeagueApiError("השרת החזיר תשובה לא תקינה. נסו שוב.", response.status);
    }
  }
  const id = (value: string) => encodeURIComponent(value);
  const json = (body: object) => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return {
    mine: (signal?: AbortSignal) => request<{ season_id: number; leagues: PrivateLeague[] }>("/me/leagues", { signal }),
    create: (name: string, description: string, key: string, signal?: AbortSignal) => request<{ league: PrivateLeague }>("/leagues", {
      ...json({ name: normalizeText(name), description: normalizeText(description) || null }),
      headers: { "Content-Type": "application/json", "Idempotency-Key": key }, signal,
    }),
    join: (code: string, signal?: AbortSignal) => request<{ league: PrivateLeague }>("/leagues/join", { ...json({ code: normalizeInviteCode(code) }), signal }),
    details: (leagueId: string, signal?: AbortSignal) => request<LeagueDetailsDto>(`/leagues/${id(leagueId)}`, { signal }),
    standings: (leagueId: string, roundId: number | null = null, signal?: AbortSignal) => request<LeagueStandingsDto>(
      `/leagues/${id(leagueId)}${roundId === null ? "" : `/rounds/${roundId}`}/standings`, { signal }),
    squad: (leagueId: string, memberId: string, seasonId: number, roundId: number, signal?: AbortSignal) => request<LeagueSquadDto>(
      `/leagues/${id(leagueId)}/members/${id(memberId)}/rounds/${roundId}/squad?season_id=${seasonId}`, { signal }),
    leave: (leagueId: string, signal?: AbortSignal) => request<void>(`/leagues/${id(leagueId)}/members/me`, { method: "DELETE", signal }),
    remove: (leagueId: string, memberId: string, signal?: AbortSignal) => request<void>(`/leagues/${id(leagueId)}/members/${id(memberId)}`, { method: "DELETE", signal }),
  };
}

export const leaguesApi = leagueClient();
