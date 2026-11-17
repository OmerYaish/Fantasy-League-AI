import { describe, expect, it } from "vitest";

import {
  EMPTY_DRAFT,
  isDraftValid,
  normalizeInviteCode,
  normalizeText,
  participantsLabel,
  positionLabel,
  positionText,
  rankStandings,
  standingsStatus,
  validateInviteCode,
  validateLeagueDraft,
  type StandingEntry,
} from "./leagues";
import { fetchMyLeagues, fetchStandings } from "./leaguesSource";

const draft = (name: string, description = "") => ({ ...EMPTY_DRAFT, name, description });

describe("league form validation", () => {
  it("requires a name and rejects whitespace-only names", () => {
    expect(validateLeagueDraft(draft("")).name).toBe("יש להזין שם לליגה.");
    expect(validateLeagueDraft(draft("   \t  ")).name).toBe("יש להזין שם לליגה.");
  });

  it("requires a letter or digit and rejects control and bidi-override characters", () => {
    expect(validateLeagueDraft(draft("!!! ---")).name).toBe("השם חייב לכלול לפחות אות או ספרה.");
    expect(validateLeagueDraft(draft("ליגה‮שלי")).name).toBe("השם מכיל תווים שאינם נתמכים.");
  });

  it("enforces length limits on the normalized name and the description", () => {
    expect(validateLeagueDraft(draft("אב")).name).toBe("השם צריך לכלול לפחות 3 תווים.");
    expect(validateLeagueDraft(draft("א".repeat(41))).name).toBe("השם יכול לכלול עד 40 תווים.");
    expect(validateLeagueDraft(draft("  א   ב  ")).name).toBe(undefined); // "א ב" is 3 characters
    expect(validateLeagueDraft(draft("ליגה", "x".repeat(201))).description).toBe("התיאור יכול לכלול עד 200 תווים.");
  });

  it("accepts a valid Hebrew name, an empty description and line breaks in the description", () => {
    expect(isDraftValid(draft("ליגת החברים 2026"))).toBe(true);
    expect(isDraftValid(draft("ליגה", "שורה ראשונה\nשורה שנייה"))).toBe(true);
    expect(normalizeText("  ליגת   חברים ")).toBe("ליגת חברים");
  });
});

describe("invitation code input", () => {
  it("reports empty and malformed input", () => {
    expect(validateInviteCode("")).toBe("יש להזין קוד הזמנה.");
    expect(validateInviteCode("  - ")).toBe("יש להזין קוד הזמנה.");
    expect(validateInviteCode("קוד123")).toBe("קוד ההזמנה יכול לכלול אותיות באנגלית וספרות בלבד.");
    expect(validateInviteCode("ab12")).toBe("קוד ההזמנה צריך לכלול בין 6 ל־12 תווים.");
    expect(validateInviteCode("A".repeat(13))).toBe("קוד ההזמנה צריך לכלול בין 6 ל־12 תווים.");
  });

  it("normalizes spaces, hyphens and case before checking the shape", () => {
    expect(normalizeInviteCode(" ab-12 cd ")).toBe("AB12CD");
    expect(validateInviteCode(" ab-12 cd ")).toBeNull();
  });
});

describe("empty states", () => {
  it("reports leagues and standings as unavailable without inventing data", async () => {
    const leagues = await fetchMyLeagues();
    expect(leagues.status).toBe("unavailable");
    const standings = await fetchStandings(null);
    expect(standingsStatus(standings)).toBe("unavailable");
    expect(standingsStatus({ status: "ready", data: { league_id: "x", entries: [] } })).toBe("empty");
  });
});

describe("standings", () => {
  const entry = (id: string, total: number | null, round: Record<number, number | null> = {}, you = false): StandingEntry => ({
    team_id: id, team_name: id, manager_name: null, total_points: total, round_points: round, is_current_user: you,
  });
  const entries = [entry("a", 50, { 5: 10 }), entry("b", 70, { 5: 4 }), entry("c", 50, { 5: 10 }), entry("d", null, {}), entry("e", 20, { 5: null })];

  it("ranks by total with shared positions for ties and unranked teams last", () => {
    const rows = rankStandings(entries, { kind: "overall" });
    expect(rows.map((r) => [r.entry.team_id, r.position, r.tied])).toEqual([
      ["b", 1, false], ["a", 2, true], ["c", 2, true], ["e", 4, false], ["d", null, false],
    ]);
    expect(rows.map(positionText)).toEqual(["1", "=2", "=2", "4", "—"]);
  });

  it("ranks a matchday by its own points and never treats a missing score as zero", () => {
    const rows = rankStandings(entries, { kind: "round", roundId: 5 });
    expect(rows.map((r) => [r.entry.team_id, r.points, r.position])).toEqual([
      ["a", 10, 1], ["c", 10, 1], ["b", 4, 3], ["d", null, null], ["e", null, null],
    ]);
  });
});

describe("Hebrew wording", () => {
  it("spells participant counts and positions in words that read correctly in RTL", () => {
    expect([0, 1, 2, 12].map(participantsLabel)).toEqual(["אין משתתפים", "משתתף אחד", "2 משתתפים", "12 משתתפים"]);
    expect(positionLabel(3, 12)).toBe("מקום 3 מתוך 12");
    expect(positionLabel(null, 12)).toBe("טרם דורג");
  });
});
