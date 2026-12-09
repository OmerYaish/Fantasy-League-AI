import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { formatPoints } from "./format";
import { pitchPoints, pitchRoundId, pitchSwitchAtMs, readyState, roundsToLoad, type RoundPointDto, type RoundPointsResponse } from "./pitchPoints";
import { windowState, type SquadWindowDto } from "./transferWindow";

// Matchday 6 (round 290): Sport5 deadline 8 Dec 19:15 Israel time; first evening 8 Dec, second evening 9 Dec.
const md5 = { round_id: 289, index: 5, first_kickoff: "2026-11-24T19:45:00+02:00", locks_at: "2026-11-24T19:15:00+02:00", completed_at: "2026-11-26T00:13:40+02:00", reopens_at: "2026-11-27T08:00:00+02:00" };
const md6 = { round_id: 290, index: 6, first_kickoff: "2026-12-08T19:45:00+02:00", locks_at: "2026-12-08T19:15:00+02:00", completed_at: null, reopens_at: null };
const md7 = { round_id: 291, index: 7, first_kickoff: "2027-01-20T19:45:00+02:00", locks_at: "2027-01-20T19:15:00+02:00", completed_at: null, reopens_at: null };
const at = (iso: string) => Date.parse(iso);
const LOCK = at(md6.locks_at);

const open: SquadWindowDto = {
  state: "open", reason: "open", editable: true, message: "חלון ההעברות פתוח.", closes_at: md6.locks_at, opens_at: null,
  time_zone: "Asia/Jerusalem", locked_matchday: md5, next_matchday: md6,
};
const inProgress: SquadWindowDto = {
  ...open, state: "locked", reason: "matchday_in_progress", editable: false, message: "מחזור 6 בעיצומו.", closes_at: null,
  locked_matchday: md6, next_matchday: md7,
};

// Squad: 10 striker (plays evening 1, scores), 11 (evening 1, official 0), 12 (evening 1, official -2),
// 13 (club plays evening 2: no record yet), 14 (on the bench, did not play: no points reported),
// 15 (no historical point record at all).
function row(player_id: number, round_id: number, points: number | null, participation: RoundPointDto["participation"],
  extra: Partial<RoundPointDto> = {}): RoundPointDto {
  return {
    player_id, round_id, points, points_reported: points !== null, participation, participation_basis: participation === "no_data" ? null : "reported",
    completeness: participation === "no_data" ? "no_data" : "complete", finality: "provisional", round_complete: false,
    captured_at: "2026-12-08T23:30:00+00:00", revision: 1, ...extra,
  };
}
const squad = [10, 11, 12, 13, 14, 15];
const response = (round_id: number, players: RoundPointDto[]): RoundPointsResponse => ({ season_id: 12, round_id, players });
const md5Points = readyState(squad, response(289, [row(10, 289, 7, "played", { finality: "final" }), row(11, 289, 2, "played"), row(14, 289, -1, "played")]));
const md6Empty = readyState(squad, response(290, []));
const md6Evening1 = readyState(squad, response(290, [
  row(10, 290, 9, "played"), row(11, 290, 0, "played"), row(12, 290, -2, "played"),
  row(13, 290, null, "no_data"), row(14, 290, null, "did_not_play"),
]));
const shown = (state: typeof md5Points) => squad.map((id) => pitchPoints(state, id));

describe("which matchday the pitch shows", () => {
  it("before the deadline: the previous (last locked) matchday", () => {
    expect(pitchRoundId(open, LOCK - 60_000, 999)).toBe(289);
    expect(pitchRoundId(open, LOCK - 1, 999)).toBe(289);
  });

  it("exactly at the deadline: the newly locked matchday, before the server is asked again", () => {
    expect(pitchRoundId(open, LOCK, 999)).toBe(290);
    expect(windowState(open, LOCK).kind).toBe("in_progress"); // editing locks at the same instant
  });

  it("after the deadline, once the server reports the lock, and for the rest of the matchday", () => {
    expect(pitchRoundId(inProgress, LOCK + 1_000, 999)).toBe(290);
    expect(pitchRoundId(inProgress, at("2026-12-09T23:59:00+02:00"), 999)).toBe(290);
    const awaiting = { ...inProgress, reason: "awaiting_reopen" as const, opens_at: "2026-12-11T08:00:00+02:00" };
    expect(pitchRoundId(awaiting, at("2026-12-10T12:00:00+02:00"), 999)).toBe(290);
  });

  it("never returns to an earlier matchday after the lock", () => {
    const times = [LOCK, LOCK + 1, LOCK + 3_600_000, at("2026-12-10T08:00:00+02:00")];
    for (const t of times) expect(pitchRoundId(open, t, 289)).toBe(290);
  });

  it("before the season's first lock there is no matchday to show", () => {
    expect(pitchRoundId({ ...open, locked_matchday: null }, LOCK - 1, 999)).toBeNull();
  });

  it("uses the fixture-based fallback only when the window cannot be verified; nothing while it loads", () => {
    expect(pitchRoundId(null, LOCK, 289)).toBe(289);
    expect(pitchRoundId({ ...open, state: "unavailable", closes_at: null }, LOCK, 289)).toBe(289);
    expect(pitchRoundId(undefined, LOCK, 289)).toBeNull();
  });

  it("schedules one clock tick at the exact lock time while the window is open", () => {
    expect(pitchSwitchAtMs(open)).toBe(LOCK);
    expect(pitchSwitchAtMs(inProgress)).toBeNull();
    expect(pitchSwitchAtMs(null)).toBeNull();
  });

  it("prefetches the next matchday while open, so zeros appear at the lock without waiting for a request", () => {
    expect(roundsToLoad(open, 289)).toEqual([289, 290]);
    expect(roundsToLoad(open, 290)).toEqual([290]);
    expect(roundsToLoad(inProgress, 290)).toEqual([290]);
    expect(roundsToLoad(undefined, null)).toEqual([]);
  });
});

describe("the value under each card", () => {
  it("before the deadline: the previous matchday's official points; missing ones show 0", () => {
    expect(shown(md5Points)).toEqual([7, 2, 0, 0, -1, 0]);
  });

  it("at the deadline and before kickoff: every player shows 0, never last matchday's points", () => {
    expect(shown(md6Empty)).toEqual([0, 0, 0, 0, 0, 0]);
  });

  it("after the first evening: positive, official zero and negative points; later fixtures and non-players show 0", () => {
    expect(shown(md6Evening1)).toEqual([9, 0, -2, 0, 0, 0]);
    expect(shown(md6Evening1).map(formatPoints)).toEqual(["9", "0", "-2", "0", "0", "0"]);
  });

  it("after the second evening and after a late correction: the newly captured values replace the shown ones", () => {
    const evening2 = readyState(squad, response(290, [
      row(10, 290, 9, "played"), row(11, 290, 0, "played"), row(12, 290, -2, "played"),
      row(13, 290, 5, "played"), row(14, 290, null, "did_not_play"),
    ]));
    expect(shown(evening2)).toEqual([9, 0, -2, 5, 0, 0]);
    const corrected = readyState(squad, response(290, [
      row(10, 290, 11, "played", { revision: 2, finality: "final" }), row(11, 290, 0, "played"), row(12, 290, -2, "played"),
      row(13, 290, 5, "played"), row(14, 290, null, "did_not_play"),
    ]));
    expect(shown(corrected)).toEqual([11, 0, -2, 5, 0, 0]);
  });

  it("keeps the data's own distinction: 0 on the card is only a presentation of a missing value", () => {
    const byId = md6Evening1.status === "ready" ? md6Evening1.byPlayer : new Map();
    expect(byId.get(11)).toMatchObject({ points: 0, points_reported: true, participation: "played" }); // reported zero
    expect(byId.get(13)).toMatchObject({ points: null, points_reported: false, participation: "no_data" }); // not yet played
    expect(byId.get(14)).toMatchObject({ points: null, points_reported: false, participation: "did_not_play" });
    expect(byId.has(15)).toBe(false); // no record is not a stored zero
  });

  it("shows — (unknown), not 0, while loading, on a failed load, or for a player not yet requested", () => {
    expect(pitchPoints({ status: "loading" }, 10)).toBeNull();
    expect(pitchPoints({ status: "error" }, 10)).toBeNull();
    expect(pitchPoints(undefined, 10)).toBeNull();
    expect(pitchPoints(md6Evening1, 99)).toBeNull();
    expect(formatPoints(pitchPoints({ status: "error" }, 10))).toBe("—");
  });
});

describe("a browser left open on My Team across the deadline", () => {
  it("switches from last matchday's points to zeros at the lock, then to official points, without a reload", () => {
    // The page holds the open window from before the deadline; points for 289 and 290 are loaded.
    const loaded = new Map([[289, md5Points], [290, md6Empty]]);
    const view = (window: SquadWindowDto, t: number, data = loaded) => {
      const round = pitchRoundId(window, t, null);
      return squad.map((id) => pitchPoints(round === null ? undefined : data.get(round), id));
    };
    expect(view(open, LOCK - 1)).toEqual([7, 2, 0, 0, -1, 0]);
    expect(view(open, LOCK)).toEqual([0, 0, 0, 0, 0, 0]); // the lock-time tick, same window DTO
    expect(view(inProgress, LOCK + 1_000)).toEqual([0, 0, 0, 0, 0, 0]); // server refresh a second later
    const afterEvening1 = new Map([[289, md5Points], [290, md6Evening1]]); // periodic reload after the sync
    expect(view(inProgress, at("2026-12-08T23:45:00+02:00"), afterEvening1)).toEqual([9, 0, -2, 0, 0, 0]);
  });
});

describe("My Team wiring", () => {
  const myTeam = readFileSync(new URL("../components/myteam/MyTeam.tsx", import.meta.url), "utf-8");
  const hook = readFileSync(new URL("../components/myteam/useRoundPoints.ts", import.meta.url), "utf-8");

  it("requests one matchday's points for the whole squad, for guests and members alike", () => {
    expect(myTeam).toContain("useRoundPoints(roundsToLoad(windowDto, shownRound), squadPlayerIds(draft.working), pointsRefresh)");
    expect(hook).toContain("api.roundPoints(rid, ids, controller.signal)");
    expect(hook).not.toMatch(/playerRound\(/); // never one request per card
  });

  it("ticks the clock at the lock and never reads the header's team results for the cards", () => {
    expect(myTeam).toContain("useNow(30_000, pitchSwitchAtMs(windowDto))");
    expect(myTeam).not.toMatch(/pointsFor[^\n]*results/);
  });
});
