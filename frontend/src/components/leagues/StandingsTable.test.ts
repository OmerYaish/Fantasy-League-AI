import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { LeagueMember, LeagueStanding, RoundScoreState } from "@/lib/leaguesSource";

import StandingsTable from "./StandingsTable";

function entry(id: string, patch: Partial<LeagueStanding> = {}): LeagueStanding {
  return {
    member_id: id, team_name: id, manager_name: "Manager", is_current_user: false,
    total_points: null, known_total: null, score_state: "unavailable", points: null, rank: null, tied: false,
    coverage: { verified: true, counted_rounds: 0, awaiting_round_ids: [], incomplete_round_ids: [], unavailable_round_ids: [] },
    rounds: [], ...patch,
  };
}
const table = (entries: LeagueStanding[], roundId: number | null = null) =>
  renderToStaticMarkup(createElement(StandingsTable, { entries, roundId }));
const body = (html: string) => html.slice(html.indexOf("<tbody>"), html.indexOf("</tbody>"));

describe("server-ranked league standings presentation", () => {
  it("preserves backend row order and competition ranks rather than recomputing them", () => {
    const html = body(table([
      entry("server-first", { points: 2, rank: 2, tied: true }),
      entry("server-second", { points: 30, rank: 4 }),
    ]));
    expect(html.indexOf("server-first")).toBeLessThan(html.indexOf("server-second"));
    expect(html).toContain('dir="ltr">=2</span>');
    expect(html).toContain('dir="ltr">4</span>');
  });

  it("distinguishes actual zero, negative points and unavailable scores in both layouts", () => {
    const html = table([entry("zero", { points: 0, rank: 1 }), entry("negative", { points: -4, rank: 2 }), entry("missing")]);
    expect(html).toContain('font-extrabold">0</span>');
    expect(html).toContain('font-extrabold">-4</span>');
    expect(html).toContain('font-extrabold">—</span>');
    expect(html).toContain("נתוני הניקוד אינם זמינים");
    expect(html).not.toContain("NaN");
  });

  it("labels known subtotals as partial and leaves their rank absent", () => {
    const html = body(table([entry("partial", { known_total: 0, score_state: "partial" })]));
    expect(html).toContain('dir="ltr">—</span>');
    expect(html).toContain('font-extrabold">0</span>');
    expect(html).toContain("סכום חלקי");
    expect(html).toContain("ללא דירוג");
  });

  it("uses selected-view backend points, not reconstructed round or overall totals", () => {
    const html = body(table([entry("selected", {
      total_points: 90, known_total: 90, points: 7, rank: 3,
      rounds: [{ round_id: 802, round_index: 2, state: "scored", points: 80 }],
    })], 802));
    expect(html).toContain('font-extrabold">7</span>');
    expect(html).not.toContain('font-extrabold">90</span>');
    expect(html).not.toContain('font-extrabold">80</span>');
  });

  it.each([
    ["not_entered", "ללא קבוצה למחזור זה"],
    ["upcoming", "המחזור טרם ננעל"],
    ["in_progress", "המחזור פעיל"],
    ["awaiting_score", "הניקוד טרם נקלט"],
    ["incomplete", "חסרים נתונים למחזור"],
    ["unavailable", "נתוני המחזור אינם זמינים"],
  ] satisfies [RoundScoreState, string][])("names %s without inventing a zero", (state, note) => {
    const html = body(table([entry("missing-round", { rounds: [{ round_id: 802, round_index: 2, state, points: null }] })], 802));
    expect(html).toContain(note);
    expect(html).toContain('font-extrabold">—</span>');
    expect(html).not.toContain('font-extrabold">0</span>');
  });

  it("shows current-user highlighting and safe names without private account fields", () => {
    const html = table([entry("me", { team_name: "<script>alert(1)</script>", manager_name: null, is_current_user: true })]);
    expect(html).toContain('aria-current="true"');
    expect(html).toContain("הקבוצה שלך");
    expect(html).toContain("שם המנהל אינו זמין");
    expect(html).not.toContain("<script>");
  });

  it.each([
    ["scored", true], ["in_progress", true], ["awaiting_score", true], ["incomplete", true],
    ["upcoming", false], ["not_entered", false], ["unavailable", false],
  ] satisfies [RoundScoreState, boolean][])("offers historical squad viewing only with server-verified eligibility: %s", (state, viewable) => {
    const html = renderToStaticMarkup(createElement(StandingsTable, {
      entries: [entry("member", { rounds: [{ round_id: 801, round_index: 1, state, points: null }] })],
      roundId: 801, onViewSquad: () => {},
    }));
    expect(html.includes('aria-label="צפייה בהרכב של member"')).toBe(viewable);
  });

  it("places authorized removal on standings rows, never on the administrator or unmatched memberships", () => {
    const members: LeagueMember[] = [
      { member_id: "owner", team_name: "Owner team", manager_name: "Owner", is_admin: true, is_current_user: true },
      { member_id: "friend", team_name: "Friend team", manager_name: "Friend", is_admin: false, is_current_user: false },
    ];
    for (const roundId of [null, 801]) {
      const html = renderToStaticMarkup(createElement(StandingsTable, {
        entries: [entry("owner"), entry("friend"), entry("unknown")], roundId,
        memberActions: { members, busy: false, onRemove: () => {} },
      }));
      expect(html).toContain('aria-label="הסרת Friend team"');
      expect(html).not.toContain('aria-label="הסרת Owner team"');
      expect(html).not.toContain('aria-label="הסרת unknown"');
      expect(html).toContain(">ניהול</th>");
    }
    expect(table([entry("friend")])).not.toContain("הסרה");
    const busy = renderToStaticMarkup(createElement(StandingsTable, {
      entries: [entry("friend")], roundId: null, memberActions: { members, busy: true, onRemove: () => {} },
    }));
    expect(busy).toMatch(/disabled="" aria-label="הסרת Friend team"/);
  });
});
