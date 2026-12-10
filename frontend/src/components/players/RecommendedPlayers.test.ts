import { readFileSync } from "node:fs";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { RecommendationsState } from "@/lib/recommendations";
import type { Player, Team } from "@/lib/types";

import RecommendedPlayers from "./RecommendedPlayers";

function player(id: number, extra: Partial<Player> = {}): Player {
  return { id, team_id: 100 + id, name: `שחקן ${id}`, position: "MID", price: 9_000_000, shirt_number: null, image_url: null, official_points: 77, official_stats: null, last_round: null, ...extra };
}
const clubs = new Map<number, Team>([[101, { id: 101, name: "ברצלונה", logo_url: null, shirt_url: null }]]);
const render = (state: RecommendationsState) => renderToStaticMarkup(createElement(RecommendedPlayers, { state, clubs, onChoose: () => null }));
const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

describe("שחקנים מומלצים", () => {
  const ready = render({ status: "ready", players: [player(1, { image_url: "https://example.invalid/p1.png" }), player(2, { position: "FWD", price: 12_000_000 })] });

  it("titles the section and shows one whole-card button per player, in the given order", () => {
    expect(ready).toContain("שחקנים מומלצים");
    const labels = [...ready.matchAll(/aria-label="([^"]+)"/g)].map((m) => m[1]);
    expect(labels).toHaveLength(2);
    expect(labels[0]).toContain("הוספת שחקן 1 לקבוצה · ברצלונה · קשר · ");
    expect(labels[1]).toContain("הוספת שחקן 2 לקבוצה · קבוצה לא ידועה · חלוץ · ");
    expect(labels.map((l) => l.match(/\d+/g))).toEqual([["1", "9"], ["2", "12"]]); // name and price only
    expect(ready.match(/<button/g)).toHaveLength(2); // nothing interactive nested inside a card
  });

  it("shows name, club, position and price, and no predicted or season points anywhere", () => {
    const t = text(ready);
    expect(t).toContain("שחקן 1 ברצלונה קשר ⁧9 מ׳⁩");
    const numbers = t.match(/\d+(\.\d+)?/g) ?? [];
    expect(numbers.filter((n) => !["1", "2", "9", "12"].includes(n))).toEqual([]); // ids in names and prices only
    expect(ready).not.toContain("77"); // season points are not on the cards either
    expect(ready).not.toMatch(/\stitle="|נקודות|צפוי|תחזית/);
  });

  it("uses the existing portrait pipeline, with its silhouette when a player has no photo", () => {
    expect(ready).toContain('src="https://example.invalid/p1.png"');
    expect(ready).toMatch(/aspect-\[5\/6\]|<svg/);
    const noPhoto = render({ status: "ready", players: [player(3)] });
    expect(noPhoto).toContain("<svg");
  });

  it("scrolls horizontally in a fixed-width card row (RTL, mobile)", () => {
    expect(ready).toMatch(/class="[^"]*flex[^"]*snap-x[^"]*overflow-x-auto/);
    expect(ready).toContain("w-[7.25rem] shrink-0");
  });

  it("has loading, empty and unavailable states that point to the list below", () => {
    expect(render({ status: "loading" })).toContain('aria-busy="true"');
    expect(text(render({ status: "ready", players: [] }))).toContain("אין כרגע שחקנים מומלצים שאפשר להוסיף למקום זה");
    expect(text(render({ status: "error" }))).toContain("ההמלצות אינן זמינות כרגע. אפשר לבחור שחקן מהרשימה שלמטה.");
  });

  it("never prints a number that is not a price, name or count (source guard)", () => {
    const source = readFileSync(new URL("./RecommendedPlayers.tsx", import.meta.url), "utf-8");
    expect(source).not.toMatch(/expected|predict|score|official_points|formatPoints/);
  });
});
