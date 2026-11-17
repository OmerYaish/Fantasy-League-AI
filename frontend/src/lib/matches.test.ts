import { describe, expect, it } from "vitest";

import { groupByDate, matchdayDateRange, matchStatus, orderedRounds, scorersFor } from "./matches";
import { sport5TimeToMs } from "./time";
import type { Fixture, MatchPlayer, Round } from "./types";

const fixture = (id: number, kickoff: string | null, extra: Partial<Fixture> = {}): Fixture => ({
  id, round_id: 1, team_a_id: 1, team_b_id: 2, kickoff, status_code: 1, is_finished: false,
  team_a_goals: null, team_b_goals: null, ...extra,
});

const player = (id: number, team: number, extra: Partial<MatchPlayer> = {}): MatchPlayer => ({
  player_id: id, team_id: team, name: `שחקן ${id}`, position: "FWD", shirt_number: null, image_url: null,
  started: true, minutes: 90, goals: 0, own_goals: 0, assists: 0, yellow_cards: 0, red_cards: 0,
  penalties_missed: 0, penalties_saved: 0, appearance_status: "verified", ...extra,
});

describe("matchStatus", () => {
  const kickoff = "2026-11-24T19:45:00";
  const at = sport5TimeToMs(kickoff)!;

  it("is finished only when Sport5 says so", () => {
    expect(matchStatus(fixture(1, kickoff, { is_finished: true, status_code: 6 }), at)).toBe("finished");
  });

  it("never claims a match is live: a passed kickoff without a result is awaiting", () => {
    expect(matchStatus(fixture(1, kickoff), at - 60_000)).toBe("upcoming");
    expect(matchStatus(fixture(1, kickoff), at + 60_000)).toBe("awaiting");
  });

  it("handles missing kickoffs and unknown status codes", () => {
    expect(matchStatus(fixture(1, null), at)).toBe("unscheduled");
    expect(matchStatus(fixture(1, kickoff, { status_code: 3 }), at)).toBe("unknown");
    expect(matchStatus(fixture(1, kickoff), null)).toBe("upcoming");
  });
});

describe("groupByDate", () => {
  it("groups by Israel calendar date in kickoff order, unscheduled last", () => {
    const groups = groupByDate([
      fixture(3, "2026-11-25T22:00:00"),
      fixture(4, null),
      fixture(1, "2026-11-24T22:00:00"),
      fixture(2, "2026-11-24T19:45:00"),
    ]);
    expect(groups.map((g) => g.key)).toEqual(["2026-11-24", "2026-11-25", "unscheduled"]);
    expect(groups[0].fixtures.map((f) => f.id)).toEqual([2, 1]);
    expect(groups[2].label).toBe("מועד טרם נקבע");
  });

  it("keeps a late Israel kickoff on its Israel date", () => {
    // 00:30 in Israel is still the previous evening in Western Europe.
    const [group] = groupByDate([fixture(1, "2026-11-25T00:30:00")]);
    expect(group.key).toBe("2026-11-25");
  });
});

describe("matchdayDateRange", () => {
  const round: Round = { id: 9, index: 5, start: "2026-11-24T19:45:00", end: "2026-11-25T22:00:00", is_current: true };

  it("uses the matchday's kickoffs, then the round dates", () => {
    expect(matchdayDateRange(round, [fixture(1, "2026-11-24T19:45:00"), fixture(2, "2026-11-25T22:00:00")])).toBe("24.11–25.11");
    expect(matchdayDateRange(round, [])).toBe("24.11–25.11");
    expect(matchdayDateRange(round, [fixture(1, "2027-01-27T22:00:00")])).toBe("27.1");
    expect(matchdayDateRange(undefined, [])).toBeNull();
  });
});

describe("orderedRounds", () => {
  it("orders by Sport5's matchday index, not by id", () => {
    const r = (id: number, index: number | null): Round => ({ id, index, start: null, end: null, is_current: false });
    expect(orderedRounds([r(30, 2), r(10, null), r(20, 1)]).map((x) => x.id)).toEqual([20, 30, 10]);
  });
});

describe("scorersFor", () => {
  it("credits own goals to the other team and keeps unknown counts", () => {
    const players = [
      player(1, 1, { goals: 2 }),
      player(2, 2, { own_goals: 1 }),
      player(3, 2, { goals: null }),
      player(4, 1, { own_goals: null }),
    ];
    expect(scorersFor(1, players).map((s) => [s.player.player_id, s.count, s.ownGoal])).toEqual([[1, 2, false], [2, 1, true]]);
    expect(scorersFor(2, players).map((s) => [s.player.player_id, s.count, s.ownGoal])).toEqual([[3, null, false]]);
  });
});
