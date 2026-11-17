// Helpers for the Rules page: everything shown is derived from season data or existing rule code.

import type { SquadRules } from "./lineup";
import { CHIP_NAME_HE } from "./scoringRules";

/** Every starting formation (defenders-midfielders-forwards) the season's line limits allow. */
export function validFormations(rules: SquadRules): string[] {
  const { GK, DEF, MID, FWD } = rules.lines;
  const outfield = rules.starters - GK.min;
  const formations: string[] = [];
  if (GK.min !== GK.max) return formations; // the page assumes a single fixed goalkeeper, as Sport5 defines
  for (let d = DEF.min; d <= DEF.max; d++) {
    for (let m = MID.min; m <= MID.max; m++) {
      const f = outfield - d - m;
      if (f >= FWD.min && f <= FWD.max) formations.push(`${d}-${m}-${f}`);
    }
  }
  return formations;
}

/** "3–5" or "1" for a line's starter range. */
export const rangeLabel = (min: number, max: number) => (min === max ? String(min) : `${min}–${max}`);

export interface ChipInfo {
  code: string;
  name: string; // Sport5's own name
  hebrew: string | null; // literal translation of the name only
}

export function chipsFromSeason(bonusTypes: Record<string, string> | undefined): ChipInfo[] {
  return Object.entries(bonusTypes ?? {})
    .sort(([a], [b]) => Number(a) - Number(b))
    .map(([code, name]) => ({ code, name, hebrew: CHIP_NAME_HE[name] ?? null }));
}
