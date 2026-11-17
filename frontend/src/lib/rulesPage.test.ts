import { describe, expect, it } from "vitest";

import { DEFAULT_RULES } from "./lineup";
import { chipsFromSeason, rangeLabel, validFormations } from "./rulesPage";

describe("rules page helpers", () => {
  it("derives every formation the line limits allow", () => {
    expect(validFormations(DEFAULT_RULES)).toEqual(["3-4-3", "3-5-2", "4-3-3", "4-4-2", "4-5-1", "5-3-2", "5-4-1"]);
  });

  it("labels ranges", () => {
    expect([rangeLabel(1, 1), rangeLabel(3, 5)]).toEqual(["1", "3–5"]);
  });

  it("lists chips from the season data, translating names only", () => {
    expect(chipsFromSeason({ "4": "BenchScore", "1": "TripleCaptain", "9": "Mystery" })).toEqual([
      { code: "1", name: "TripleCaptain", hebrew: "קפטן משולש" },
      { code: "4", name: "BenchScore", hebrew: "ניקוד ספסל" },
      { code: "9", name: "Mystery", hebrew: null },
    ]);
    expect(chipsFromSeason(undefined)).toEqual([]);
  });
});
