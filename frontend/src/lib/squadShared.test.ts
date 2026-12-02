import { describe, expect, it } from "vitest";

import shared from "../../../shared/squad-validation-cases.json";
import type { SquadDto } from "./api";
import type { SquadRules } from "./lineup";
import { validateSquad } from "./squad";
import { fromDto } from "./teamSync";
import type { Player, Position } from "./types";

// The same cases run in backend/tests/teams/test_squad_rules.py: client and server must agree.

type SharedPlayer = { id: number; team_id: number; position: Position | null; price: number | null };

const players = new Map<number, Player>(
  (shared.players as SharedPlayer[]).map((p) => [
    p.id,
    { ...p, name: `Player ${p.id}`, shirt_number: null, image_url: null, official_points: null } as unknown as Player,
  ]),
);

function rules(overrides: { budget?: number } = {}): SquadRules {
  const r = { ...shared.rules, ...overrides };
  const lines = Object.fromEntries(Object.entries(r.lines).map(([p, [min, max]]) => [p, { min, max }])) as SquadRules["lines"];
  return { starters: r.starters, lines, budget: r.budget, maxPerClub: r.max_per_club, transfersPerMatchday: null };
}

describe("shared squad validation cases", () => {
  for (const c of shared.cases) {
    it(c.name, () => {
      const squad = fromDto({ ...shared.base, ...c.patch } as SquadDto);
      const result = validateSquad(squad, players, rules((c as { rules?: { budget?: number } }).rules));
      expect(result.complete, result.issues.join(" | ")).toBe(c.valid);
      if (!c.valid) expect(result.issues.length).toBeGreaterThan(0);
    });
  }

  it("derives the formation from the starters", () => {
    expect(validateSquad(fromDto(shared.base as SquadDto), players, rules()).formation).toBe("4-4-2");
  });
});
