import type { Fixture, MatchDetail, Player, PlayerDetail, Season, Team } from "./types";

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

export const api = {
  season: (signal?: AbortSignal) => getJson<Season>("/api/seasons/current", signal),
  teams: (signal?: AbortSignal) => getJson<Team[]>("/api/teams", signal),
  fixtures: (signal?: AbortSignal) => getJson<Fixture[]>("/api/fixtures", signal),
  players: (signal?: AbortSignal) => getJson<Player[]>("/api/players", signal),
  player: (id: number, signal?: AbortSignal) => getJson<PlayerDetail>(`/api/players/${id}`, signal),
  match: (id: number, signal?: AbortSignal) => getJson<MatchDetail>(`/api/fixtures/${id}`, signal),
};
