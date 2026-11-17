import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import {
  cleanSheetPoints,
  formatSigned,
  goalPoints,
  goalsConcededPoints,
  minutesPoints,
  SCORING,
  SCORING_GROUPS,
  UNVERIFIED_CARD_COMBOS,
} from "./scoringRules";

// The backend scoring engine is the source of truth; this guards the Rules page against drift.
const rulesPy = readFileSync(resolve(__dirname, "../../../backend/app/scoring/rules.py"), "utf8");
const constant = (name: string) => {
  const m = new RegExp(`^${name}\\s*=\\s*(-?\\d+)`, "m").exec(rulesPy);
  if (!m) throw new Error(`${name} not found in rules.py`);
  return Number(m[1]);
};

describe("scoring values match backend/app/scoring/rules.py", () => {
  it("per-event values", () => {
    expect(SCORING.fullMinutesThreshold).toBe(constant("FULL_MINUTES_THRESHOLD"));
    expect(SCORING.assist).toBe(constant("ASSIST_POINTS"));
    expect(SCORING.ownGoal).toBe(constant("OWN_GOAL_POINTS"));
    expect(SCORING.yellowCard).toBe(constant("YELLOW_CARD_POINTS"));
    expect(SCORING.redCard).toBe(constant("RED_CARD_POINTS"));
    expect(SCORING.penaltyMissed).toBe(constant("PENALTY_MISSED_POINTS"));
    expect(SCORING.penaltyCaused).toBe(constant("PENALTY_CAUSED_POINTS"));
    expect(SCORING.penaltyWon).toBe(constant("PENALTY_WON_POINTS"));
    expect(SCORING.penaltySaved).toBe(constant("PENALTY_SAVED_POINTS"));
    expect(SCORING.cleanSheet).toBe(constant("CLEAN_SHEET_POINTS"));
  });

  it("goal values by position and the positions with clean sheets", () => {
    const m = /^GOAL_POINTS\s*=\s*\{([^}]*)\}/m.exec(rulesPy)!;
    const parsed = Object.fromEntries([...m[1].matchAll(/Position\.(\w+):\s*(\d+)/g)].map(([, p, v]) => [p, Number(v)]));
    expect(SCORING.goal).toEqual(parsed);
    const cs = /^CLEAN_SHEET_POSITIONS\s*=\s*frozenset\(\{([^}]*)\}\)/m.exec(rulesPy)!;
    expect([...cs[1].matchAll(/Position\.(\w+)/g)].map((x) => x[1]).sort()).toEqual([...SCORING.cleanSheetPositions].sort());
  });

  it("unverified card combinations match the values quoted in the engine", () => {
    const scoringPy = readFileSync(resolve(__dirname, "../../../backend/app/scoring/scoring.py"), "utf8");
    expect(scoringPy).toContain(`rules: 2Y = ${UNVERIFIED_CARD_COMBOS.twoYellows}, Y+R = ${UNVERIFIED_CARD_COMBOS.yellowAndRed}`);
  });

  it("formulas behave like the engine's", () => {
    expect(rulesPy).toMatch(/return 2 if minutes >= FULL_MINUTES_THRESHOLD else 1/);
    expect(rulesPy).toMatch(/return max\(0, goals - 1\)/);
    expect(rulesPy).toMatch(/return -max\(0, goals_conceded - 1\)/);
    expect([0, 1, 59, 60, 90].map(minutesPoints)).toEqual([1, 1, 1, 2, 2]);
    expect([0, 1, 2, 3].map((g) => goalPoints(g, "FWD"))).toEqual([0, 4, 9, 14]);
    expect(goalPoints(1, "GK")).toBe(7);
    expect([cleanSheetPoints(90, 0, "DEF"), cleanSheetPoints(59, 0, "GK"), cleanSheetPoints(90, 0, "MID"), cleanSheetPoints(90, 1, "GK")]).toEqual([4, 0, 0, 0]);
    expect([0, 1, 2, 4].map((c) => goalsConcededPoints(c, "DEF"))).toEqual([0, 0, -1, -3]);
    expect(goalsConcededPoints(4, "FWD")).toBe(0);
  });
});

describe("scoring table", () => {
  it("covers every engine scoring component once", () => {
    const keys = SCORING_GROUPS.flatMap((g) => g.rows.map((r) => r.key));
    expect(new Set(keys).size).toBe(keys.length);
    expect(keys).toEqual(expect.arrayContaining(["appearance", "full", "goal", "multi", "assist", "penaltyWon", "clean", "conceded", "penaltySaved", "yellow", "red", "ownGoal", "penaltyMissed", "penaltyCaused"]));
  });

  it("shows position differences derived from the rules", () => {
    const row = (key: string) => SCORING_GROUPS.flatMap((g) => g.rows).find((r) => r.key === key)!;
    expect(row("clean").values).toEqual({ GK: 4, DEF: 4, MID: 0, FWD: 0 });
    expect(row("conceded").values).toEqual({ GK: -1, DEF: -1, MID: 0, FWD: 0 });
    expect(row("goal").values).toEqual({ GK: 7, DEF: 6, MID: 5, FWD: 4 });
  });

  it("formats signs with a true minus sign", () => {
    expect([4, -1, 0].map(formatSigned)).toEqual(["+4", "−1", "0"]);
  });
});
