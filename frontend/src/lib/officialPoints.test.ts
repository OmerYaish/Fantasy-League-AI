import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import {
  dataNotes,
  defaultRound,
  finalityView,
  historyCell,
  participationView,
  pointsView,
  roundOptions,
  statRows,
  utcMs,
  type OfficialRoundDetail,
  type OfficialRoundSummary,
  type OfficialStat,
} from "./officialPoints";
import type { Round } from "./types";

const stat = (over: Partial<OfficialStat> & Pick<OfficialStat, "key">): OfficialStat => ({
  native_key: over.key,
  label: over.key,
  unit: "count",
  available: true,
  count: 0,
  official_points: 0,
  applies_to_position: true,
  ...over,
});

// Shaped like the real round-289 record of a substitute who scored and assisted (9 points).
const scorer: OfficialRoundDetail = {
  season_id: 12,
  player_id: 952,
  round_id: 289,
  status: "captured",
  points: 9,
  points_reported: true,
  participation: "played",
  participation_basis: "reported",
  participation_evidence: "match_sheet_substitute_in",
  completeness: "complete",
  stats_row: "present",
  finality: "provisional",
  round_complete: true,
  captured_at: "2026-12-04T20:40:00",
  revision: 1,
  stats: [
    stat({ key: "minutes", label: "דקות", unit: "minutes", count: 44, official_points: 1 }),
    stat({ key: "substitute_in", label: "נכנס כמחליף", count: 1, official_points: 0 }),
    stat({ key: "goals", label: "שערים", count: 1, official_points: 5 }),
    stat({ key: "assists", label: "בישולים", count: 1, official_points: 3 }),
    stat({ key: "yellow", label: "צהוב", count: 0, official_points: 0 }),
    stat({ key: "own_goals", label: "שער עצמי", available: false, count: null, official_points: null }),
  ],
  games: [],
  category_points: { source: "sport5", sum: 9, equals_total: true },
};

const notCaptured: OfficialRoundDetail = {
  ...scorer,
  status: "not_captured",
  points: null,
  points_reported: false,
  participation: null,
  participation_basis: null,
  participation_evidence: null,
  completeness: null,
  finality: null,
  stats: [],
  category_points: null,
};

describe("pointsView", () => {
  it("shows Sport5's points exactly", () => {
    expect(pointsView(scorer)).toEqual({ value: "9", note: null });
  });

  it("keeps a reported zero as 0", () => {
    expect(pointsView({ status: "captured", points: 0, points_reported: true })).toEqual({ value: "0", note: null });
  });

  it("never turns unreported points into a zero", () => {
    expect(pointsView({ status: "captured", points: null, points_reported: false })).toEqual({ value: "—", note: "לא דווחו נקודות" });
    expect(pointsView({ status: "captured", points: 0, points_reported: false }).value).toBe("—");
  });

  it("says when the round was not captured at all", () => {
    expect(pointsView(notCaptured)).toEqual({ value: "—", note: "לא נקלטו נתונים" });
  });
});

describe("participationView", () => {
  const base = { status: "captured" as const, participation_basis: "reported" as const };

  it("tells a starter from a substitute", () => {
    expect(participationView({ ...base, participation: "played", participation_evidence: "match_sheet_substitute_in" })).toEqual({
      label: "שיחק",
      detail: "נכנס כמחליף",
      tone: "good",
    });
    expect(participationView({ ...base, participation: "played", participation_evidence: "match_sheet_started" }).detail).toBe("פתח בהרכב");
  });

  it("explains an unused substitute", () => {
    expect(participationView({ ...base, participation: "did_not_play", participation_evidence: "match_sheet_bench_unused" }).detail).toBe(
      "ישב על הספסל ולא נכנס",
    );
  });

  it("explains a player inferred absent from complete match sheets", () => {
    const v = participationView({
      status: "captured",
      participation: "did_not_play",
      participation_basis: "inferred_from_complete_match_sheets",
      participation_evidence: null,
    });
    expect(v).toEqual({ label: "לא שיחק", detail: "לא הופיע בסגל של אף משחק במחזור", tone: "neutral" });
  });

  it("flags conflicting and missing participation instead of guessing", () => {
    expect(participationView({ ...base, participation: "no_data", participation_evidence: "conflict" }).label).toBe("השתתפות לא ודאית");
    expect(participationView({ ...base, participation: null, participation_evidence: null })).toEqual({
      label: "אין נתוני השתתפות",
      detail: null,
      tone: "warn",
    });
    expect(participationView(notCaptured).label).toBe("אין נתונים רשמיים");
  });
});

describe("finalityView and dataNotes", () => {
  it("labels provisional and final rounds", () => {
    expect(finalityView(scorer)).toEqual({ label: "זמני", tone: "warn" });
    expect(finalityView({ status: "captured", finality: "final" })).toEqual({ label: "סופי", tone: "good" });
    expect(finalityView(notCaptured)).toBeNull();
  });

  it("notes provisional, partial and missing data", () => {
    expect(dataNotes(scorer)).toEqual(["הנקודות עשויות להתעדכן עד לפרסום הסופי של ספורט5."]);
    expect(dataNotes({ ...scorer, finality: "final", completeness: "partial" })).toEqual([
      "נקלטו נתונים רשמיים חלקיים בלבד למחזור זה; פירוט נוסף עשוי להיות זמין בספורט5.",
    ]);
    expect(dataNotes({ ...scorer, completeness: "no_data" })).toEqual(["לא נקלטו מספיק נתונים רשמיים לקביעת ההשתתפות במחזור זה."]);
    expect(dataNotes(notCaptured)).toEqual([]);
  });

  it("notes when category points do not add up to the total", () => {
    const notes = dataNotes({ ...scorer, finality: "final", category_points: { source: "sport5", sum: 8, equals_total: false } });
    expect(notes).toEqual(["סכום הנקודות לפי קטגוריות שונה מסך הנקודות שמסר ספורט5."]);
  });
});

describe("statRows", () => {
  it("does not hide captured categories whose values are unknown", () => {
    expect(statRows([stat({ key: "assists", count: null, official_points: 0 })], false))
      .toMatchObject([{ key: "assists", count: "—", points: "0" }]);
  });
  it("lists only categories with a value by default, with exact counts and Sport5's points", () => {
    expect(statRows(scorer.stats, false).map((r) => [r.key, r.count, r.points, r.pointsTone])).toEqual([
      ["minutes", "44", "+1", "plus"],
      ["substitute_in", "1", "0", "zero"],
      ["goals", "1", "+5", "plus"],
      ["assists", "1", "+3", "plus"],
    ]);
  });

  it("shows zeros as 0 and unsent categories as —", () => {
    const all = statRows(scorer.stats, true);
    expect(all).toHaveLength(6);
    expect(all.find((r) => r.key === "yellow")).toMatchObject({ count: "0", points: "0", available: true });
    expect(all.find((r) => r.key === "own_goals")).toMatchObject({ count: "—", points: "—", pointsTone: "unknown", available: false });
  });

  it("signs negative points with a true minus and keeps unknown categories by native key", () => {
    const rows = statRows(
      [stat({ key: "conceded", count: 1, official_points: -1 }), stat({ key: "x", native_key: "NewThing", label: null, count: 2, official_points: 0 })],
      false,
    );
    expect(rows[0]).toMatchObject({ points: "−1", pointsTone: "minus" });
    expect(rows[1]).toMatchObject({ label: "NewThing", count: "2" });
  });

  it("returns nothing for a player with no scoring events", () => {
    expect(statRows([stat({ key: "minutes" }), stat({ key: "goals" })], false)).toEqual([]);
  });
});

describe("round selection", () => {
  const rounds: Round[] = [
    { id: 290, index: 6, start: "2026-12-08T17:45:00Z", end: null, is_current: true },
    { id: 285, index: 1, start: "2026-09-16T16:45:00Z", end: null, is_current: false },
    { id: 289, index: 5, start: "2026-11-24T17:45:00Z", end: null, is_current: false },
    { id: 286, index: 2, start: "2026-09-30T16:45:00Z", end: null, is_current: false },
  ];
  const summary = (round_id: number, points: number | null, reported = true): OfficialRoundSummary => ({
    round_id,
    points,
    points_reported: reported,
    participation: "played",
    participation_basis: "reported",
    completeness: "complete",
    finality: "provisional",
    round_complete: true,
    captured_at: null,
    revision: 1,
  });
  const now = Date.parse("2026-12-06T10:00:00Z");

  it("offers started matchdays in season order and marks which are captured", () => {
    const options = roundOptions(rounds, [summary(289, 9)], now);
    expect(options).toEqual([
      { round_id: 285, index: 1, captured: false, points: null },
      { round_id: 286, index: 2, captured: false, points: null },
      { round_id: 289, index: 5, captured: true, points: 9 },
    ]);
  });

  it("does not offer a matchday that has not started", () => {
    expect(roundOptions(rounds, [], now).map((o) => o.round_id)).not.toContain(290);
  });

  it("keeps unreported points null in the option", () => {
    expect(roundOptions(rounds, [summary(289, null, false)], now).find((o) => o.round_id === 289)?.points).toBeNull();
  });

  it("defaults to the latest captured matchday, else the latest started", () => {
    expect(defaultRound(roundOptions(rounds, [summary(286, 2), summary(289, 9)], now))).toBe(289);
    expect(defaultRound(roundOptions(rounds, [], now))).toBe(289);
    expect(defaultRound([])).toBeNull();
  });
});

describe("utcMs", () => {
  it("reads zone-less backend times as UTC", () => {
    expect(utcMs("2026-12-04T20:40:00")).toBe(Date.parse("2026-12-04T20:40:00Z"));
    expect(utcMs("2026-12-04T22:40:00+02:00")).toBe(Date.parse("2026-12-04T20:40:00Z"));
    expect(utcMs(null)).toBeNull();
    expect(utcMs("not a date")).toBeNull();
  });
});

describe("official matchday history", () => {
  const rounds: Round[] = [
    { id: 285, index: 1, start: "2026-09-16T16:45:00Z", end: null, is_current: false },
    { id: 289, index: 5, start: "2026-11-24T17:45:00Z", end: null, is_current: false },
  ];
  const now = Date.parse("2026-12-06T10:00:00Z");
  const captured = (round_id: number, points: number | null, points_reported: boolean): OfficialRoundSummary => ({
    round_id, points, points_reported, participation: null, participation_basis: null, completeness: "complete",
    finality: "provisional", round_complete: true, captured_at: null, revision: 1,
  });

  it("shows Sport5's points, a reported zero, unreported points and uncaptured rounds differently", () => {
    expect(historyCell({ round_id: 289, index: 5, captured: true, points: 9 })).toEqual({ value: "9", note: null, spoken: "9 נקודות" });
    expect(historyCell({ round_id: 289, index: 5, captured: true, points: 0 }).value).toBe("0");
    expect(historyCell({ round_id: 289, index: 5, captured: true, points: -2 }).value).toBe("−2");
    expect(historyCell({ round_id: 289, index: 5, captured: true, points: null })).toMatchObject({ value: "—", note: "לא דווח" });
    expect(historyCell({ round_id: 285, index: 1, captured: false, points: null })).toMatchObject({ value: "—", note: "לא נקלט" });
  });

  it("marks every matchday not captured for a player with no official history", () => {
    const cells = roundOptions(rounds, [], now).map(historyCell);
    expect(cells.map((c) => c.note)).toEqual(["לא נקלט", "לא נקלט"]);
    expect(cells.every((c) => c.value === "—")).toBe(true);
  });

  it("builds history only from official summaries", () => {
    const options = roundOptions(rounds, [captured(289, 0, true)], now);
    expect(options.map((o) => historyCell(o).value)).toEqual(["—", "0"]);
    expect(roundOptions(rounds, [captured(289, null, false)], now).map((o) => historyCell(o).note)).toEqual(["לא נקלט", "לא דווח"]);
  });

  it("no longer shows the legacy history with reconstructed points in player details", () => {
    const source = readFileSync(new URL("../components/players/PlayerDetails.tsx", import.meta.url), "utf-8");
    expect(source).not.toMatch(/MatchdayPoints|reconstructed/);
    expect(source).toContain("<OfficialMatchday");
  });

  it("summarizes only Sport5's season points, not appearances or averages from rebuilt lineups", () => {
    const source = readFileSync(new URL("../components/players/PlayerDetails.tsx", import.meta.url), "utf-8");
    expect(source).toContain("stats.official_points");
    expect(source).not.toMatch(/stats\.(appearances|average_points)|ממוצע להופעה|"הופעות"/);
  });
});
