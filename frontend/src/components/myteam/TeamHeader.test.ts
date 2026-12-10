import { readFileSync } from "node:fs";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { headerFigures, rowHint, seasonHint, seasonTotalView, type MatchdayResultDto } from "@/lib/matchdayResults";

import TeamHeader from "./TeamHeader";

const md5: MatchdayResultDto = { round_id: 289, round_index: 5, status: "final", total: 40 };
const md6: MatchdayResultDto = { round_id: 290, round_index: 6, status: "provisional", total: 31 };

function header(results: MatchdayResultDto[]) {
  const f = headerFigures(results);
  const season = seasonTotalView(f.season);
  return renderToStaticMarkup(
    createElement(TeamHeader, {
      matchdayIndex: 7, totalMatchdays: 17, remainingBudget: 2_500_000, squadCost: 97_500_000,
      matchdayPoints: f.matchdayPoints, matchdayHint: f.latest ? rowHint(f.latest) : undefined,
      totalPoints: season.value, totalNote: season.note ?? undefined, totalHint: seasonHint(f.season),
      transfers: { value: "0/3", hint: "העברות למחזור" },
    }),
  );
}

/** Each figure: [label, the value element's class, value text]. */
function figures(html: string) {
  return [...html.matchAll(/<dt[^>]*>([^<]+)<\/dt><dd class="([^"]+)">([^<]+)<\/dd>/g)].map((m) => [m[1], m[2], m[3]]);
}

describe("My Team header", () => {
  it("shows the matchday points and the season total as the same kind of figure", () => {
    const rows = figures(header([md5, md6]));
    expect(rows.map((r) => r[0])).toEqual(["תקציב פנוי", "העברות", "נקודות במחזור", "סה״כ נקודות"]);
    const matchday = rows[2];
    const total = rows[3];
    expect([matchday[2], total[2]]).toEqual(["31", "71"]); // stored totals: 31, and 40 + 31, nothing added
    expect(total[1]).toBe(matchday[1]); // identical size, weight, alignment and colour
  });

  it("never labels scores as provisional, but still names missing data", () => {
    const html = header([md5, md6]);
    expect(html).not.toMatch(/זמני|provisional|Provisional|ממתין לאישור/);
    expect(html).toContain("מחזור 6");
    expect(html).toContain("2 מחזורים");
    const missing = header([md5, { round_id: 290, round_index: 6, status: "incomplete", total: null }]);
    expect(missing).toContain("מחזור 6 · חסרים נתונים");
    expect(missing).toContain("חלקי: מחזור 6 ממתין לנתונים");
    expect(missing).toMatch(/text-amber whitespace-normal[^"]*">חלקי/); // shown on phones too
  });

  it("shows — when there is no result yet", () => {
    const rows = figures(header([]));
    expect([rows[2][2], rows[3][2]]).toEqual(["—", "—"]);
  });

  it("keeps the title row to the matchday (the season total moved into the figures)", () => {
    const source = readFileSync(new URL("./TeamHeader.tsx", import.meta.url), "utf-8");
    expect(source).not.toContain("סה״כ <span");
    expect(source).toContain('className="grid grid-cols-2 gap-y-4 sm:grid-cols-4"');
  });
});
