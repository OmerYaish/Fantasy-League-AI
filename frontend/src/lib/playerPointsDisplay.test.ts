import { readFileSync } from "node:fs";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import PlayerCard from "@/components/myteam/PlayerCard";

import { formatPlayerPoints, formatPoints } from "./format";
import { cardPoints, readyState } from "./pitchPoints";
import type { Player } from "./types";

// Product decision: wherever a player's fantasy points are shown, a matchday without reported points (did not
// play, unused substitute, not in the squad, match not played yet, data not captured) is shown as 0. This is
// presentation only: the data keeps null apart from a reported 0, and team totals keep "—" for "no result".

const player = (id: number): Player => ({ id, team_id: 1, name: `שחקן ${id}`, position: "FWD", price: 8_000_000, shirt_number: null, image_url: null, official_points: null, official_stats: null, last_round: null });

function card(points: number | null, role: "captain" | "vice" | null = null) {
  return renderToStaticMarkup(createElement(PlayerCard, { player: player(1), club: undefined, points, role, onSelect: () => {} }));
}
const shown = (html: string) => html.match(/<span class="num">([^<]*)<\/span><span[^>]*>נק׳<\/span>/)?.[1];

describe("player points are numbers", () => {
  it("formats reported, zero, negative and missing points", () => {
    expect([12, 0, -3, null, undefined].map(formatPlayerPoints)).toEqual(["12", "0", "-3", "0", "0"]);
    expect(formatPoints(null)).toBe("—"); // team totals: unchanged
  });

  it("pitch cards show the value, a reported 0, negatives, and 0 when nothing is reported, always with נק׳", () => {
    expect(shown(card(9))).toBe("9");
    expect(shown(card(0))).toBe("0");
    expect(shown(card(-2))).toBe("-2");
    expect(shown(card(null))).toBe("0"); // match not played yet / nothing loaded
    expect(card(null)).toContain('aria-label="שחקן 1, 0 נקודות"');
    expect(card(null)).not.toMatch(/—|אין נקודות|לא שיחק|לא דווח|לא נקלט/);
  });

  it("missing records, unused substitutes and players outside the squad are 0 on the pitch; the captain stays doubled", () => {
    const state = readyState([1, 2, 3, 4], {
      season_id: 12, round_id: 290,
      players: [
        { player_id: 1, points: 6, points_reported: true, participation: "played" },
        { player_id: 2, points: null, points_reported: false, participation: "did_not_play" },
        { player_id: 3, points: -1, points_reported: true, participation: "played" },
      ],
    } as never);
    expect(cardPoints(state, 1, 1)).toBe(12); // captain doubled
    expect(cardPoints(state, 3, 3)).toBe(-2); // a doubled negative stays negative
    expect(cardPoints(state, 2, 1)).toBe(0); // unused substitute
    expect(cardPoints(state, 4, 1)).toBe(0); // no record at all (not in the matchday squad)
    expect(cardPoints(state, 2, 2)).toBe(0); // a missing captain is 0, never doubled into anything
    expect(cardPoints(undefined, 1, 1)).toBeNull(); // nothing loaded: the data says "unknown" ...
    expect(shown(card(cardPoints(undefined, 1, 1), "captain"))).toBe("0"); // ... and the card shows 0
  });
});

// Missing-data and non-participation wording that must not appear in player-point or player-statistics displays.
const MISSING_WORDING =
  /לא דווח|לא נקלט|טרם נקלט|אין נקודות|אין נתוני השתתפות|אין נתונים רשמיים|לא שיחק|ישב על הספסל|לא נכלל|לא הופיע|לא נמסר|ללא אירועי ניקוד|השתתפות לא ודאית|נתונים רשמיים חלקיים|אי־התאמה|סכום הנקודות לפי/;

describe("every player-point display uses the zero formatter and no missing-data wording", () => {
  const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf-8");
  const displays = {
    "pitch and bench cards": "../components/myteam/PlayerCard.tsx",
    "add-player list (season points)": "../components/players/AddPlayersPanel.tsx",
    "player details (season points)": "../components/players/PlayerDetails.tsx",
    "player matchday history and detail": "../components/players/OfficialMatchday.tsx",
    "matchday history helpers": "./officialPoints.ts",
  };

  for (const [name, path] of Object.entries(displays)) {
    it(name, () => {
      const source = read(path).replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
      expect(source).not.toMatch(MISSING_WORDING);
      expect(source).not.toMatch(/formatPoints\(/); // team-total formatter ("—") is not used for players
    });
  }

  it("the matchday history shows every round's points the same way (no dimmed or dashed 'missing' style)", () => {
    const source = read("../components/players/OfficialMatchday.tsx");
    expect(source).not.toContain("border-dashed");
    expect(source).toContain("{formatPlayerPoints(game.points)} נק׳");
  });
});

describe("player details hide unavailable statistics instead of explaining them", () => {
  it("renders nothing for an empty breakdown, and only Sport5's own rows otherwise", () => {
    const source = readFileSync(new URL("../components/players/OfficialMatchday.tsx", import.meta.url), "utf-8");
    expect(source).toContain("if (!hasStats(stats)) return null;");
    expect(source).not.toMatch(/notice-info|dataNotes/);
  });

  it("does not print the data source or when it was captured (the API still returns captured_at)", () => {
    for (const file of ["OfficialMatchday.tsx", "PlayerDetails.tsx"]) {
      const source = readFileSync(new URL(`../components/players/${file}`, import.meta.url), "utf-8");
      // Rendered text only: code comments may still explain where the numbers come from.
      const rendered = source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
      expect(rendered, file).not.toMatch(/ספורט\s?5|Sport5|UEFA|מקור:|נקלט|captured_at/);
    }
    // The next match's kickoff (a real match date) is still shown.
    expect(readFileSync(new URL("../components/players/PlayerDetails.tsx", import.meta.url), "utf-8")).toContain("formatDateTime(nextKickoff)");
  });
});

describe("Add Player panel scrolling (structure; the behaviour itself is checked in a real browser)", () => {
  const panel = readFileSync(new URL("../components/players/AddPlayersPanel.tsx", import.meta.url), "utf-8");
  const modal = readFileSync(new URL("../components/ui/Modal.tsx", import.meta.url), "utf-8");

  it("locks the page behind the panel and behind modals with the one shared lock", () => {
    expect(panel).toContain("useScrollLock();");
    expect(modal).toContain("useScrollLock();");
    expect(modal).not.toContain("document.body.style.overflow");
  });

  it("scrolls recommendations, filters and list in one contained area (no second vertical scroller)", () => {
    expect(panel.match(/overflow-y-auto/g)).toHaveLength(1);
    expect(panel).toMatch(/data-scroll-area className="min-h-0 flex-1 overflow-y-auto overscroll-contain"/);
    const area = panel.indexOf("data-scroll-area");
    expect(panel.indexOf("<RecommendedPlayers")).toBeGreaterThan(area);
    expect(panel.indexOf("<PlayerFilters")).toBeGreaterThan(area);
  });

  it("keeps the recommendations row scrolling sideways on its own", () => {
    const recs = readFileSync(new URL("../components/players/RecommendedPlayers.tsx", import.meta.url), "utf-8");
    expect(recs).toMatch(/overflow-x-auto overscroll-x-contain/);
  });
});
