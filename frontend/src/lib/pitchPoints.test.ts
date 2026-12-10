import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { formatPoints } from "./format";
import type { MatchdayResultDto } from "./matchdayResults";
import {
  cardPoints, draftIsShownSquad, effectiveCaptainId, pitchPoints, pitchRoundId, pitchSwitchAtMs, readyState, roundsToLoad,
  type RoundPointDto, type RoundPointsResponse, type RoundPointsState,
} from "./pitchPoints";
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

describe("captain's card: effective contribution", () => {
  // Round 290 as stored: Haaland (1039) captain, played, 6 official; Havertz (1274) vice, unused substitute, 0;
  // Ulreich (1297) bench goalkeeper who played, -2; Mauro Júnior (1689) in no matchday squad, no points.
  const ids = [1039, 1274, 1297, 1689, 1574];
  const round290 = readyState(ids, response(290, [
    row(1039, 290, 6, "played"), row(1274, 290, 0, "did_not_play"), row(1297, 290, -2, "played"),
    row(1689, 290, null, "did_not_play"), row(1574, 290, 5, "played"),
  ]));
  const result = (status: MatchdayResultDto["status"], effective: number | null, round_id = 290): MatchdayResultDto => ({
    round_id, round_index: 6, status, total: status === "incomplete" ? null : 31, effective_captain_id: effective,
  });
  const lockedSquad = { captainId: 1039, viceCaptainId: 1274, isShownSquad: true };
  const cards = (state: RoundPointsState, effective: number | null) => ids.map((id) => cardPoints(state, id, effective));

  it("doubles Haaland's 6 to 12 from the stored provisional result, and nobody else", () => {
    const effective = effectiveCaptainId(round290, 290, [result("provisional", 1039)], lockedSquad);
    expect(effective).toBe(1039);
    expect(cards(round290, effective)).toEqual([12, 0, -2, 0, 5]);
  });

  it("uses a final result the same way", () => {
    expect(effectiveCaptainId(round290, 290, [result("final", 1039)], lockedSquad)).toBe(1039);
  });

  it("follows the stored decision even when the draft on the pitch has a different captain", () => {
    const laterDraft = { captainId: 1574, viceCaptainId: 1039, isShownSquad: false };
    const effective = effectiveCaptainId(round290, 290, [result("provisional", 1039)], laterDraft);
    expect(cards(round290, effective)).toEqual([12, 0, -2, 0, 5]);
  });

  it("doubles nobody when the stored result says nobody was doubled", () => {
    expect(effectiveCaptainId(round290, 290, [result("provisional", null)], lockedSquad)).toBeNull();
    expect(cards(round290, null)).toEqual([6, 0, -2, 0, 5]);
  });

  it("ignores another matchday's result (no fallback to earlier rounds)", () => {
    const draft = { ...lockedSquad, isShownSquad: false };
    expect(effectiveCaptainId(round290, 290, [result("final", 1574, 289)], draft)).toBeNull();
  });

  it("doubles negative captain points: -2 becomes -4", () => {
    const state = readyState([7], response(290, [row(7, 290, -2, "played")]));
    const effective = effectiveCaptainId(state, 290, [], { captainId: 7, viceCaptainId: 8, isShownSquad: true });
    expect(cardPoints(state, 7, effective)).toBe(-4);
  });

  it("keeps a captain's official 0 at 0", () => {
    const state = readyState([7], response(290, [row(7, 290, 0, "played")]));
    expect(cardPoints(state, 7, effectiveCaptainId(state, 290, [], { captainId: 7, viceCaptainId: 8, isShownSquad: true }))).toBe(0);
  });

  it("moves the multiplier to a vice-captain who played when the captain did not, never doubling both", () => {
    const state = readyState([7, 8], response(290, [row(7, 290, 0, "did_not_play"), row(8, 290, 4, "played")]));
    const effective = effectiveCaptainId(state, 290, [], { captainId: 7, viceCaptainId: 8, isShownSquad: true });
    expect(effective).toBe(8);
    expect([cardPoints(state, 7, effective), cardPoints(state, 8, effective)]).toEqual([0, 8]);
    // The stored result says the same once the matchday is scored.
    expect(effectiveCaptainId(state, 290, [result("provisional", 8)], { captainId: 7, viceCaptainId: 8, isShownSquad: true })).toBe(8);
  });

  it("doubles nobody when neither captain nor vice-captain played", () => {
    const state = readyState([7, 8], response(290, [row(7, 290, 0, "did_not_play"), row(8, 290, 0, "did_not_play")]));
    expect(effectiveCaptainId(state, 290, [], { captainId: 7, viceCaptainId: 8, isShownSquad: true })).toBeNull();
  });

  it("decides nothing while the captain's data is missing; his card keeps the 0 fallback", () => {
    const pending = readyState([7, 8], response(290, [row(8, 290, 4, "played")])); // captain's club plays evening 2
    expect(effectiveCaptainId(pending, 290, [], { captainId: 7, viceCaptainId: 8, isShownSquad: true })).toBeNull();
    const noData = readyState([7, 8], response(290, [row(7, 290, null, "no_data"), row(8, 290, 4, "played")]));
    expect(effectiveCaptainId(noData, 290, [], { captainId: 7, viceCaptainId: 8, isShownSquad: true })).toBeNull();
    expect(cardPoints(md6Empty, 10, 10)).toBe(0);
  });

  it("does not take the vice-captain's turn while the captain's participation is unknown", () => {
    const state = readyState([7, 8], response(290, [row(8, 290, 4, "played")]));
    expect(effectiveCaptainId(state, 290, [], { captainId: 7, viceCaptainId: 8, isShownSquad: true })).not.toBe(8);
  });

  it("falls back to the records for an incomplete stored result, without trusting its null captain", () => {
    expect(effectiveCaptainId(round290, 290, [result("incomplete", null)], lockedSquad)).toBe(1039);
  });

  it("never applies the fallback to a draft that is not the shown matchday's squad", () => {
    expect(effectiveCaptainId(round290, 290, [], { ...lockedSquad, isShownSquad: false })).toBeNull();
  });

  it("shows nothing doubled before points load, and unknown stays unknown", () => {
    expect(effectiveCaptainId({ status: "loading" }, 290, [], lockedSquad)).toBeNull();
    expect(cardPoints({ status: "loading" }, 1039, 1039)).toBeNull();
    expect(cardPoints(round290, 999, 999)).toBeNull(); // not requested
    expect(effectiveCaptainId(round290, null, [result("final", 1039)], lockedSquad)).toBeNull();
  });

  it("leaves the official records untouched (display only)", () => {
    const before = JSON.stringify([...(round290 as Extract<RoundPointsState, { status: "ready" }>).byPlayer]);
    cards(round290, effectiveCaptainId(round290, 290, [result("provisional", 1039)], lockedSquad));
    expect(JSON.stringify([...(round290 as Extract<RoundPointsState, { status: "ready" }>).byPlayer])).toBe(before);
    expect(pitchPoints(round290, 1039)).toBe(6); // raw value, as player details show it
  });

  it("knows when the pitch shows the shown matchday's locked squad", () => {
    expect(draftIsShownSquad(inProgress, LOCK + 1)).toBe(true);
    expect(draftIsShownSquad(open, LOCK - 1)).toBe(false); // cards show matchday 5; the draft is for 6
    expect(draftIsShownSquad(open, LOCK)).toBe(true); // at the lock the cards switch to matchday 6
    expect(draftIsShownSquad(null, LOCK)).toBe(false);
    expect(draftIsShownSquad({ ...open, state: "unavailable" }, LOCK)).toBe(false);
  });
});
