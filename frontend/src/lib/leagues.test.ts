import { describe, expect, it } from "vitest";

import {
  EMPTY_DRAFT,
  isDraftValid,
  normalizeInviteCode,
  normalizeText,
  participantsLabel,
  validateInviteCode,
  validateLeagueDraft,
} from "./leagues";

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
    expect(validateInviteCode("קוד123")).toBe("קוד ההזמנה מכיל תווים שאינם נתמכים.");
    expect(validateInviteCode("ab12")).toBe("קוד ההזמנה צריך לכלול 12 תווים.");
    expect(validateInviteCode("A".repeat(13))).toBe("קוד ההזמנה צריך לכלול 12 תווים.");
    for (const ambiguous of ["I", "L", "O", "U"]) expect(validateInviteCode(ambiguous.repeat(12))).not.toBeNull();
  });

  it("normalizes spaces, hyphens and case before checking the shape", () => {
    expect(normalizeInviteCode(" ab-12 cd ")).toBe("AB12CD");
    expect(validateInviteCode(" ab-12 cd-34 ef-56 ")).toBeNull();
  });
});

describe("Hebrew wording", () => {
  it("spells participant counts and positions in words that read correctly in RTL", () => {
    expect([0, 1, 2, 12].map(participantsLabel)).toEqual(["אין משתתפים", "משתתף אחד", "2 משתתפים", "12 משתתפים"]);
  });
});
