// Data access for leagues, kept apart from the components. There are no accounts and no league
// persistence yet, so every source reports "unavailable"; no request is made and nothing is invented.
// When the backend exists, these functions become API calls returning the same shapes.

import type { LeagueDataState, LeagueMembership, LeagueStandings } from "./leagues";

export const LEAGUES_UNAVAILABLE_REASON = "שמירת ליגות, חשבונות משתמש וטבלאות דירוג טרם זמינים במערכת.";

export async function fetchMyLeagues(): Promise<LeagueDataState<LeagueMembership[]>> {
  return { status: "unavailable", reason: LEAGUES_UNAVAILABLE_REASON };
}

export async function fetchStandings(leagueId: string | null): Promise<LeagueDataState<LeagueStandings>> {
  void leagueId;
  return { status: "unavailable", reason: LEAGUES_UNAVAILABLE_REASON };
}
