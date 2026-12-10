import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { EMPTY_SQUAD, type Squad } from "./lineup";
import {
  chooseOnce,
  recommendationKey,
  recommendationRequest,
  recommendationsState,
  recommendedPlayers,
  type RecommendationsResponse,
} from "./recommendations";
import type { Player, Position } from "./types";

function player(id: number, position: Position = "FWD", price = 8_000_000, team = id): Player {
  return { id, team_id: team, name: `שחקן ${id}`, position, price, shirt_number: null, image_url: null, official_points: 40, official_stats: null, last_round: null };
}
const pool = [1, 2, 3, 4, 5, 6, 7].map((id) => player(id));
const ok = (ids: number[]): RecommendationsResponse => ({
  status: "ok",
  round_id: 291,
  players: ids.map((id) => ({ player_id: id, name: `שחקן ${id}`, team_id: id, club: "מועדון", position: "FWD", price: 8_000_000 })),
});

describe("recommendation request", () => {
  it("sends the draft as it is now and the clicked slot, and nothing else", () => {
    const squad: Squad = { ...EMPTY_SQUAD, starters: { ...EMPTY_SQUAD.starters, FWD: [9] }, captainId: 9 };
    expect(recommendationRequest(squad, { kind: "starter", position: "MID" })).toEqual({
      squad: { starters: { GK: [], DEF: [], MID: [], FWD: [9] }, bench: { GK: null, DEF: null, MID: null, FWD: null }, captain_id: 9, vice_captain_id: null },
      slot: { kind: "starter", position: "MID" },
    });
  });

  it("asks again only when the draft or the slot changes", () => {
    const a = recommendationKey(EMPTY_SQUAD, { kind: "bench", position: "GK" });
    expect(recommendationKey(EMPTY_SQUAD, { kind: "bench", position: "GK" })).toBe(a);
    expect(recommendationKey(EMPTY_SQUAD, { kind: "starter", position: "GK" })).not.toBe(a);
  });
});

describe("recommended cards", () => {
  it("keeps the server's order (best first) and returns the page's own Player objects", () => {
    const shown = recommendedPlayers(ok([5, 2, 7]), pool, new Set());
    expect(shown.map((p) => p.id)).toEqual([5, 2, 7]);
    expect(shown[0]).toBe(pool[4]); // the same object the regular list hands to the add action
  });

  it("shows at most five, skips unknown, duplicate and already selected players", () => {
    expect(recommendedPlayers(ok([1, 2, 3, 4, 5, 6, 7]), pool, new Set()).map((p) => p.id)).toEqual([1, 2, 3, 4, 5]);
    expect(recommendedPlayers(ok([99, 3, 3, 4]), pool, new Set([4])).map((p) => p.id)).toEqual([3]);
  });

  it("fewer than five, none, and an unavailable model are distinct states", () => {
    expect(recommendationsState(ok([2]), pool, new Set())).toEqual({ status: "ready", players: [pool[1]] });
    expect(recommendationsState(ok([]), pool, new Set())).toEqual({ status: "ready", players: [] });
    expect(recommendationsState({ status: "unavailable", reason: "inference_failed", players: [] }, pool, new Set())).toEqual({ status: "error" });
  });

  it("a press uses the given add action once; a rejection frees the card, an acceptance does not", () => {
    const calls: number[] = [];
    const busy = { current: false };
    const reject = (p: Player) => (calls.push(p.id), "אין מספיק תקציב");
    expect(chooseOnce(busy, reject, pool[0])).toBe("אין מספיק תקציב");
    expect(busy.current).toBe(false);
    const accept = (p: Player) => (calls.push(p.id), null);
    expect(chooseOnce(busy, accept, pool[0])).toBeNull();
    expect(chooseOnce(busy, accept, pool[0])).toBeNull(); // a double press is ignored
    expect(calls).toEqual([1, 1]);
  });
});

describe("Add Player panel wiring", () => {
  const panel = readFileSync(new URL("../components/players/AddPlayersPanel.tsx", import.meta.url), "utf-8");
  const myTeam = readFileSync(new URL("../components/myteam/MyTeam.tsx", import.meta.url), "utf-8");

  it("recommended cards call the panel's one add action, the same as the list and the details sheet", () => {
    expect(panel).toContain("<RecommendedPlayers state={recommended} clubs={clubs} onChoose={tryAdd} />");
    expect(panel).toContain("onAdd={() => void tryAdd(p)}");
    expect(panel).toContain("onClick={() => void tryAdd(detailsPlayer)}");
    expect(panel).toMatch(/const tryAdd = \(player: Player\): string \| null => \{\r?\n\s+const reason = onSelect\(player\);/);
    expect(myTeam).toContain("onSelect={onSelectForSlot}");
    expect(myTeam).toContain("squad={squad}");
  });

  it("puts the recommendations above the regular list, which stays in place", () => {
    const section = panel.indexOf("<RecommendedPlayers");
    expect(section).toBeGreaterThan(0);
    expect(section).toBeLessThan(panel.indexOf("<PlayerFilters"));
    expect(section).toBeLessThan(panel.indexOf("results.map((p) =>"));
  });
});
