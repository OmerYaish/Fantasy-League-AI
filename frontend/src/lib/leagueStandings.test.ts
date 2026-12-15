import { describe, expect, it } from "vitest";

import { standingsRounds } from "./leagueStandings";
import type { LeagueStandingsDto } from "./leaguesSource";

function data(): LeagueStandingsDto {
  return {
    league_id: "league", season_id: 77, round_id: null, server_time: "2026-10-01T12:00:00Z",
    schedule_verified: true, coverage_verified: true, entries: [],
    available_rounds: [
      { round_id: 801, round_index: 1, locked_at: "2026-09-16T16:15:00Z" },
      { round_id: 802, round_index: 2, locked_at: "2026-09-30T16:15:00Z" },
    ],
  };
}

describe("league matchday selector", () => {
  it("uses the backend's verified lock list even without scores or eligible member rows", () => {
    expect(standingsRounds(data())).toEqual([{ id: 801, label: "מחזור 1" }, { id: 802, label: "מחזור 2" }]);
  });

  it("never falls back to member score coverage when no lock is verified", () => {
    const standings = data();
    standings.available_rounds = [];
    standings.schedule_verified = false;
    standings.entries.push({
      member_id: "member", team_name: null, manager_name: null, is_current_user: true,
      total_points: null, known_total: 0, score_state: "unavailable", points: null, rank: null, tied: false,
      coverage: { verified: false, counted_rounds: 1, awaiting_round_ids: [], incomplete_round_ids: [], unavailable_round_ids: [] },
      rounds: [
        { round_id: 801, round_index: 1, state: "scored", points: 0 },
        { round_id: 803, round_index: 3, state: "upcoming", points: null },
      ],
    });
    expect(standingsRounds(standings)).toEqual([]);
  });

  it("includes a newly locked, unscored round only when supplied by the backend, without reading the browser clock", () => {
    const standings = data();
    standings.available_rounds.push({ round_id: 803, round_index: null, locked_at: "2099-12-01T12:00:00Z" });
    expect(standingsRounds(standings).at(-1)).toEqual({ id: 803, label: "מחזור מזהה 803" });
  });
});
