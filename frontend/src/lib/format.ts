import type { Position } from "./types";

export const POSITION_LABEL: Record<Position, string> = {
  GK: "שוער",
  DEF: "מגן",
  MID: "קשר",
  FWD: "חלוץ",
};

export const POSITION_LINE_LABEL: Record<Position, string> = {
  GK: "שוער",
  DEF: "הגנה",
  MID: "קישור",
  FWD: "התקפה",
};

/**
 * 8500000 -> "9 מ׳" (מיליון), rounded for display only; the numeric values stay exact everywhere else.
 * The text is wrapped in a right-to-left isolate (U+2067 … U+2069), so "מ׳" always sits visually to the
 * left of the number, even inside left-to-right number styling.
 */
export function formatPrice(price: number | null | undefined): string {
  if (price === null || price === undefined) return "—";
  const millions = Math.round(price / 1_000_000) || 0; // `|| 0` turns -0 into 0
  return `⁧${millions} מ׳⁩`;
}

/**
 * A player's fantasy points as shown anywhere on the site (pitch cards, player lists, player details, matchday
 * history). Product decision: a player without reported points for a matchday (did not play, unused substitute,
 * match not played yet, data not captured) is shown as 0, never as "—" or a "not played / not reported" label.
 * Presentation only: the data keeps null (missing) apart from a reported 0, and nothing is computed from this
 * string. Negative points are kept. Team totals use formatPoints, where "—" still means "no result".
 */
export function formatPlayerPoints(points: number | null | undefined): string {
  return points === null || points === undefined ? "0" : String(points);
}

/** Team points (header, standings), with an em dash when there is no result (never a made-up zero). */
export function formatPoints(points: number | null | undefined): string {
  return points === null || points === undefined ? "—" : String(points);
}

export function formatAverage(avg: number | null | undefined): string {
  return avg === null || avg === undefined ? "—" : avg.toFixed(1);
}

/** Card name: drops the first given name ("מרכוס רשפורד" -> "רשפורד", keeps "ואן דייק"). */
export function shortName(name: string | null): string {
  if (!name) return "—";
  const parts = name.trim().split(/\s+/);
  return parts.length > 1 ? parts.slice(1).join(" ") : parts[0];
}

// Hebrew labels for Sport5 statsData components.
export const STAT_LABEL: Record<string, string> = {
  MinutesPlayed: "דקות משחק",
  OpenLineup: "פתח בהרכב",
  SubstituteIn: "נכנס כמחליף",
  SubstituteOut: "הוחלף",
  Goals: "שערים",
  Assists: "בישולים",
  CleanGames: "שער נקי",
  GoalsAbsorbed: "ספיגות",
  YellowCards: "כרטיס צהוב",
  RedCards: "כרטיס אדום",
  OwnGoals: "שער עצמי",
  PenaltiesMissed: "החמצת פנדל",
  PenaltiesStopped: "עצירת פנדל",
  CausedPenalty: "גרימת פנדל",
  FailedForPenalty: "סחיטת פנדל",
};
