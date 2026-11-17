// Squad shape and starting-lineup rules. The formation is never chosen: it follows from the starters.

import type { Position, Season } from "./types";
import { POSITIONS } from "./types";

type LineLimits = Record<Position, { min: number; max: number }>;

// Product rules (used only where the season API does not provide a value).
const DEFAULT_STARTERS = 11;
export const LINE_LIMITS: LineLimits = {
  GK: { min: 1, max: 1 },
  DEF: { min: 3, max: 5 },
  MID: { min: 3, max: 5 },
  FWD: { min: 1, max: 3 },
};

/** Season rules relevant to squad building, read from GET /api/seasons/current. */
export interface SquadRules {
  starters: number;
  lines: LineLimits;
  budget: number | null; // null = not provided by the API
  maxPerClub: number | null;
  transfersPerMatchday: number | null;
}

export const DEFAULT_RULES: SquadRules = {
  starters: DEFAULT_STARTERS,
  lines: LINE_LIMITS,
  budget: null,
  maxPerClub: null,
  transfersPerMatchday: null,
};

export function rulesFromSeason(season: Season): SquadRules {
  const lines = { ...LINE_LIMITS };
  for (const rule of season.rules.positions) {
    if (rule.position && rule.min_starters !== null && rule.max_starters !== null) {
      lines[rule.position] = { min: rule.min_starters, max: rule.max_starters };
    }
  }
  return {
    starters: season.rules.starters ?? DEFAULT_STARTERS,
    lines,
    budget: season.rules.starting_budget,
    maxPerClub: season.rules.max_players_per_team,
    transfersPerMatchday: season.rules.substitutions_per_round,
  };
}

/** A squad draft: starters per line, exactly one bench slot per position, captain and vice-captain. */
export interface Squad {
  starters: Record<Position, number[]>;
  bench: Record<Position, number | null>;
  captainId: number | null;
  viceCaptainId: number | null;
}

export const EMPTY_SQUAD: Squad = {
  starters: { GK: [], DEF: [], MID: [], FWD: [] },
  bench: { GK: null, DEF: null, MID: null, FWD: null },
  captainId: null,
  viceCaptainId: null,
};

/** Where a selected player would go: decided by the "+" that was clicked. */
export type SlotTarget = { kind: "starter"; position: Position } | { kind: "bench"; position: Position };

export interface LineSlots {
  position: Position;
  playerIds: number[];
  requiredEmpty: number; // empty slots needed to reach the line minimum
  canAddMore: boolean; // one optional extra slot (line below its maximum and fewer than 11 starters)
}

export function starterCount(squad: Squad): number {
  return POSITIONS.reduce((n, p) => n + squad.starters[p].length, 0);
}

/** Lines of the pitch: the players present plus the empty slots the rules still allow. */
export function pitchLines(squad: Squad, rules: SquadRules = DEFAULT_RULES): LineSlots[] {
  const total = starterCount(squad);
  const requiredTotal = POSITIONS.reduce((n, p) => n + Math.max(0, rules.lines[p].min - squad.starters[p].length), 0);
  return POSITIONS.map((position) => {
    const count = squad.starters[position].length;
    const requiredEmpty = Math.max(0, rules.lines[position].min - count);
    const roomBeyondMinimums = rules.starters - total - requiredTotal;
    return {
      position,
      playerIds: squad.starters[position],
      requiredEmpty,
      canAddMore: count + requiredEmpty < rules.lines[position].max && roomBeyondMinimums > 0,
    };
  });
}

export function formationLabel(squad: Squad, rules: SquadRules = DEFAULT_RULES): string | null {
  const counts = POSITIONS.map((p) => squad.starters[p].length);
  if (counts.reduce((a, b) => a + b, 0) !== rules.starters) return null;
  return counts.slice(1).join("-");
}
