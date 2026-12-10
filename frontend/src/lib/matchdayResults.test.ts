import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import {
  headerFigures,
  matchdayRows,
  rowHint,
  seasonTotal,
  seasonTotalView,
  type MatchdayResultDto,
  type MatchdayState,
  type MatchdayStatusDto,
} from "./matchdayResults";

const result = (over: Partial<MatchdayResultDto>): MatchdayResultDto => ({ round_id: 289, round_index: 5, status: "final", total: 10, ...over });

describe("headerFigures", () => {
  it("is empty for a user with no results", () => {
    expect(headerFigures([])).toEqual({ latest: null, matchdayPoints: null, season: { kind: "none" } });
    expect(seasonTotalView(seasonTotal([]))).toEqual({ value: null, note: null });
  });

  it("keeps the latest matchday's points apart from the season total", () => {
    const f = headerFigures([result({ round_id: 289, round_index: 5, total: 30 }), result({ round_id: 288, round_index: 4, total: 34 })]);
    expect(f.latest?.round_id).toBe(289);
    expect(f.latest && rowHint(f.latest)).toBe("מחזור 5");
    expect(f.matchdayPoints).toBe(30);
    expect(f.season).toEqual({ kind: "complete", points: 64, counted: 2, pending: [], awaiting: [], provisional: false });
    expect(seasonTotalView(f.season)).toEqual({ value: 64, note: null });
  });
});

describe("seasonTotal", () => {
  const final4 = result({ round_id: 288, round_index: 4, status: "final", total: 34 });
  const incomplete6 = result({ round_id: 290, round_index: 6, status: "incomplete", total: null });

  it("sums a final earlier matchday and marks the total partial while the latest is incomplete", () => {
    const f = headerFigures([final4, incomplete6]);
    expect(f.matchdayPoints).toBeNull(); // the incomplete matchday is never shown as 0
    expect(f.season).toEqual({ kind: "partial", points: 34, counted: 1, pending: [6], awaiting: [], provisional: false });
    expect(seasonTotalView(f.season)).toEqual({ value: 34, note: "חלקי: מחזור 6 ממתין לנתונים" });
  });

  it("says pending, not zero, when no matchday has a total yet", () => {
    const t = seasonTotal([incomplete6]);
    expect(t).toEqual({ kind: "pending", pending: [6], awaiting: [] });
    expect(seasonTotalView(t)).toEqual({ value: null, note: "ממתין לנתונים: מחזור 6" });
  });

  it("names several pending matchdays", () => {
    const t = seasonTotal([final4, result({ round_id: 289, round_index: 5, status: "incomplete", total: null }), incomplete6]);
    expect(seasonTotalView(t).note).toBe("חלקי: מחזורים 5, 6 ממתינים לנתונים");
  });

  it("shows provisional totals as stored, without a provisional label (the status itself is kept)", () => {
    const corrected = result({ round_id: 289, round_index: 5, status: "provisional", total: 31 }); // revision 2, as stored
    const t = seasonTotal([final4, corrected]);
    expect(t).toEqual({ kind: "complete", points: 65, counted: 2, pending: [], awaiting: [], provisional: true });
    expect(seasonTotalView(t)).toEqual({ value: 65, note: null });
    expect(seasonTotalView(seasonTotal([final4, corrected, incomplete6])).note).toBe("חלקי: מחזור 6 ממתין לנתונים");
    const latest = headerFigures([final4, corrected]).latest;
    expect(latest && rowHint(latest)).toBe("מחזור 5");
    const missing = headerFigures([final4, result({ round_id: 289, round_index: 5, status: "incomplete", total: null })]).latest;
    expect(missing && rowHint(missing)).toBe("מחזור 5 · חסרים נתונים"); // missing data is still named
  });

  it("counts only matchdays the team has results for (no participation before its first entry)", () => {
    // The team joined at matchday 4: matchdays 1-3 have no result and are neither zero nor pending.
    const t = seasonTotal([final4, result({ round_id: 289, round_index: 5, total: 30 })]);
    expect(t).toMatchObject({ kind: "complete", points: 64, counted: 2, pending: [] });
  });

  it("keeps a real zero total as zero", () => {
    expect(seasonTotal([result({ total: 0 })])).toMatchObject({ kind: "complete", points: 0 });
  });
});

describe("matchday states from the server", () => {
  const md = (round_id: number, round_index: number, state: MatchdayState, entered = state !== "not_entered"): MatchdayStatusDto => ({
    round_id,
    round_index,
    state,
    entered,
    entry_round_id: entered ? round_id : null,
    locks_at: null,
    completed_at: null,
  });
  const final4 = result({ round_id: 288, round_index: 4, status: "final", total: 34 });

  it("never counts matchdays before the team's first entry", () => {
    const states = [md(285, 1, "not_entered"), md(286, 2, "not_entered"), md(288, 4, "scored"), md(290, 6, "upcoming")];
    expect(seasonTotal([final4], states)).toEqual({ kind: "complete", points: 34, counted: 1, pending: [], awaiting: [], provisional: false });
    expect(matchdayRows([final4], states).map((r) => r.round_id)).toEqual([288]);
  });

  it("does not treat a future matchday with a saved squad as overdue", () => {
    const states = [md(288, 4, "scored"), md(290, 6, "upcoming", true)];
    const f = headerFigures([final4], states);
    expect(f.season).toMatchObject({ kind: "complete", points: 34, awaiting: [] });
    expect(f.latest?.round_id).toBe(288);
    expect(f.matchdayPoints).toBe(34);
  });

  it("does not call a matchday in progress overdue, but shows it as the current matchday", () => {
    const states = [md(288, 4, "scored"), md(290, 6, "in_progress")];
    const f = headerFigures([final4], states);
    expect(f.season).toMatchObject({ kind: "complete", points: 34 });
    expect(f.matchdayPoints).toBeNull();
    expect(f.latest && rowHint(f.latest)).toBe("מחזור 6 · בעיצומו");
  });

  it("shows a completed matchday with no score as awaiting scoring, never as zero", () => {
    const states = [md(290, 6, "awaiting_score")];
    const f = headerFigures([], states);
    expect(f.matchdayPoints).toBeNull();
    expect(f.latest).toMatchObject({ round_id: 290, kind: "awaiting_score" });
    expect(f.latest && rowHint(f.latest)).toBe("מחזור 6 · ממתין לחישוב");
    expect(f.season).toEqual({ kind: "pending", pending: [], awaiting: [6] });
    expect(seasonTotalView(f.season)).toEqual({ value: null, note: "ממתין לחישוב: מחזור 6" });
  });

  it("marks the season total partial when a scored and an unscored eligible matchday both exist", () => {
    const states = [md(288, 4, "scored"), md(289, 5, "awaiting_score"), md(290, 6, "upcoming")];
    const t = seasonTotal([final4], states);
    expect(t).toEqual({ kind: "partial", points: 34, counted: 1, pending: [], awaiting: [5], provisional: false });
    expect(seasonTotalView(t).note).toBe("חלקי: מחזור 5 ממתין לחישוב");
  });

  it("names incomplete and unscored matchdays together; a provisional one is counted without a label", () => {
    const provisional5 = result({ round_id: 289, round_index: 5, status: "provisional", total: 20 });
    const incomplete6 = result({ round_id: 290, round_index: 6, status: "incomplete", total: null });
    const states = [md(288, 4, "scored"), md(289, 5, "scored"), md(290, 6, "scored"), md(291, 7, "awaiting_score")];
    const view = seasonTotalView(seasonTotal([final4, provisional5, incomplete6], states));
    expect(view).toEqual({ value: 54, note: "חלקי: מחזור 6 ממתין לנתונים, מחזור 7 ממתין לחישוב" });
  });

  it("uses a corrected final result as stored once it replaces the provisional one", () => {
    const corrected = result({ round_id: 289, round_index: 5, status: "final", total: 31 }); // revision 2 replaced the provisional one
    const states = [md(288, 4, "scored"), md(289, 5, "scored")];
    expect(seasonTotalView(seasonTotal([final4, corrected], states))).toEqual({ value: 65, note: null });
  });

  it("falls back to stored results alone when the schedule could not be verified", () => {
    expect(seasonTotal([final4], null)).toMatchObject({ kind: "complete", points: 34, awaiting: [] });
    expect(headerFigures([], null)).toEqual({ latest: null, matchdayPoints: null, season: { kind: "none" } });
  });

  it("is empty for a team that has only future matchdays", () => {
    expect(headerFigures([], [md(290, 6, "upcoming", true)])).toEqual({ latest: null, matchdayPoints: null, season: { kind: "none" } });
  });
});

describe("My Team page", () => {
  const myTeam = readFileSync(new URL("../components/myteam/MyTeam.tsx", import.meta.url), "utf-8");

  it("no longer renders the standalone matchday results section", () => {
    expect(myTeam).not.toMatch(/ניקוד מחזורים|MatchdayResults/);
  });

  it("shows each card's points for the window's matchday only, never a player's own latest round", () => {
    expect(myTeam).toContain("(p: Player) => cardPoints(shownPoints, p.id, doubled)");
    expect(myTeam).toContain("effectiveCaptainId(shownPoints, shownRound, storedResults,");
    expect(myTeam).toContain("pitchRoundId(windowDto, now,");
    expect(myTeam).not.toMatch(/last_round/);
  });

  it("feeds the header only with stored results, never invented figures", () => {
    expect(myTeam).toContain("matchdayPoints={results?.matchdayPoints ?? null}");
    expect(myTeam).toContain("totalPoints={seasonFigure?.value ?? null}");
    expect(myTeam).toMatch(/resultsKey = userId === null \? null/); // guests never request results
  });
});
