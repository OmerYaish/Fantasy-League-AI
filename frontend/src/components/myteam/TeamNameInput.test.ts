import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { teamNameError } from "@/lib/teamName";

import TeamHeader from "./TeamHeader";
import TeamNameInput from "./TeamNameInput";

describe("team naming", () => {
  it("rejects blank/default names, overlong Unicode names, and control characters", () => {
    for (const name of ["", "  ", "קבוצה ללא שם", " קבוצה ללא שם ", "x".repeat(31), "🏆".repeat(31),
      "\tTeam", "Team\n", "a\u0000b", "a\u007fb", "a\u200fb", "a\u202eb"]) {
      expect(teamNameError(name), JSON.stringify(name)).not.toBeNull();
    }
    expect(teamNameError("  אלופות אירופה  ")).toBeNull();
    expect(teamNameError("🏆".repeat(30))).toBeNull();
    expect(teamNameError("<b>Champions</b>")).toBeNull();
  });

  it("blocks the independent name save until valid, including while a request is pending", () => {
    for (const [value, busy, disabled] of [["", false, true], ["x".repeat(31), false, true],
      ["אלופות אירופה", true, true], ["אלופות אירופה", false, false]] as const) {
      const html = renderToStaticMarkup(createElement(TeamNameInput, { value, busy, onChange: () => {}, onSave: () => {} }));
      const button = html.match(/<button[^>]*>/)?.[0];
      expect(button?.includes("disabled=")).toBe(disabled);
      expect(html).toContain("לא ניתן לשנות את השם");
      expect(html).toContain("אינה משנה את ההרכב");
    }
  });

  it("changes only the page heading to the saved plain-text name and keeps an unnamed fallback", () => {
    const render = (name: string | null) => renderToStaticMarkup(createElement(TeamHeader, {
      name, matchdayIndex: null, totalMatchdays: null, remainingBudget: null, squadCost: 0,
      matchdayPoints: null, totalPoints: null, transfers: { value: "0", hint: "" },
    }));
    for (const name of [null, "", "  ", "קבוצה ללא שם"]) {
      expect(render(name)).toMatch(/<h1[^>]*>הקבוצה שלי<\/h1>/);
    }
    expect(render("<b>Champions</b>")).toMatch(/<h1[^>]*>&lt;b&gt;Champions&lt;\/b&gt;<\/h1>/);
    expect(render("<b>Champions</b>")).not.toContain("<b>");
  });
});
