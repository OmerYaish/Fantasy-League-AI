// Fantasy scoring, as implemented by the backend scoring engine (backend/app/scoring/rules.py and
// scoring.py), which reproduces Sport5's own per-component points. This is the frontend's single copy
// of those values; scoringRules.test.ts reads rules.py and fails if the two ever disagree.
// Display only: the frontend computes no official points.

import type { Position } from "./types";

export const SCORING = {
  fullMinutesThreshold: 60,
  appearancePoints: 1, // any appearance, including 0 recorded minutes
  fullMinutesPoints: 2, // 60 minutes or more
  goal: { GK: 7, DEF: 6, MID: 5, FWD: 4 } as Record<Position, number>,
  multiGoalBonusPerExtraGoal: 1, // brace +1, hat-trick +2, ...
  assist: 3,
  ownGoal: -3,
  yellowCard: -1,
  redCard: -3,
  penaltyMissed: -2,
  penaltyCaused: -3,
  penaltyWon: 2,
  penaltySaved: 4,
  cleanSheet: 4,
  cleanSheetPositions: ["GK", "DEF"] as Position[],
  goalsConcededPerGoalFromSecond: -1,
  goalsConcededPositions: ["GK", "DEF"] as Position[],
} as const;

// Same formulas as rules.py (used for worked examples on the Rules page).
export const minutesPoints = (minutes: number) =>
  minutes >= SCORING.fullMinutesThreshold ? SCORING.fullMinutesPoints : SCORING.appearancePoints;

export const multiGoalBonus = (goals: number) => Math.max(0, goals - 1) * SCORING.multiGoalBonusPerExtraGoal;

export const goalPoints = (goals: number, position: Position) => goals * SCORING.goal[position] + multiGoalBonus(goals);

export function cleanSheetPoints(minutes: number, conceded: number, position: Position): number {
  const eligible = SCORING.cleanSheetPositions.includes(position) && minutes >= SCORING.fullMinutesThreshold;
  return eligible && conceded === 0 ? SCORING.cleanSheet : 0;
}

export function goalsConcededPoints(conceded: number, position: Position): number {
  if (!SCORING.goalsConcededPositions.includes(position)) return 0;
  const extra = Math.max(0, conceded - 1);
  return extra === 0 ? 0 : SCORING.goalsConcededPerGoalFromSecond * extra;
}

// Stated by Sport5's rules page (quoted in a rules.py comment) but never observed in Sport5's event data:
// the engine flags these matches as uncertain, so the page shows them as requiring confirmation.
export const UNVERIFIED_CARD_COMBOS = { twoYellows: -3, yellowAndRed: -4 } as const;

/** One row of the scoring table: a value per position, or a single value that applies to all. */
export interface ScoringRow {
  key: string;
  label: string;
  values: Record<Position, number> | number;
  note?: string;
}

const byPosition = (f: (p: Position) => number): Record<Position, number> => ({ GK: f("GK"), DEF: f("DEF"), MID: f("MID"), FWD: f("FWD") });

export const SCORING_GROUPS: { title: string; rows: ScoringRow[] }[] = [
  {
    title: "דקות משחק",
    rows: [
      { key: "appearance", label: "הופעה (פחות מ־60 דקות)", values: SCORING.appearancePoints, note: "כולל שחקן שנכנס בתוספת הזמן" },
      { key: "full", label: "60 דקות ומעלה", values: SCORING.fullMinutesPoints, note: "במקום נקודת ההופעה, לא בנוסף לה" },
    ],
  },
  {
    title: "התקפה",
    rows: [
      { key: "goal", label: "שער", values: { ...SCORING.goal } },
      { key: "multi", label: "בונוס על כל שער נוסף במשחק", values: SCORING.multiGoalBonusPerExtraGoal, note: "צמד: +1, שלושער: +2" },
      { key: "assist", label: "בישול", values: SCORING.assist },
      { key: "penaltyWon", label: "סחיטת פנדל", values: SCORING.penaltyWon },
    ],
  },
  {
    title: "הגנה",
    rows: [
      {
        key: "clean",
        label: "שער נקי",
        values: byPosition((p) => cleanSheetPoints(SCORING.fullMinutesThreshold, 0, p)),
        note: "בתנאי ששיחק 60 דקות לפחות ולא ספג בזמן שהיה על המגרש",
      },
      {
        key: "conceded",
        label: "כל שער שנספג החל מהשני",
        values: byPosition((p) => (SCORING.goalsConcededPositions.includes(p) ? SCORING.goalsConcededPerGoalFromSecond : 0)),
        note: "רק שערים שנספגו בזמן שהשחקן היה על המגרש, ללא תלות בדקות",
      },
      { key: "penaltySaved", label: "עצירת פנדל", values: SCORING.penaltySaved },
    ],
  },
  {
    title: "עבירות וטעויות",
    rows: [
      { key: "yellow", label: "כרטיס צהוב", values: SCORING.yellowCard },
      { key: "red", label: "כרטיס אדום", values: SCORING.redCard },
      { key: "ownGoal", label: "שער עצמי", values: SCORING.ownGoal },
      { key: "penaltyMissed", label: "החמצת פנדל", values: SCORING.penaltyMissed },
      { key: "penaltyCaused", label: "גרימת פנדל", values: SCORING.penaltyCaused },
    ],
  },
];

/** "+4", "−1", "0": signed, with a real minus sign so it reads correctly in RTL tables. */
export function formatSigned(value: number): string {
  if (value > 0) return `+${value}`;
  if (value < 0) return `−${Math.abs(value)}`;
  return "0";
}

// Sport5 chip (bonus) names, as listed in the season data. Only the names are known: their effects,
// availability and timing are not defined anywhere in the data or the engine.
export const CHIP_NAME_HE: Record<string, string> = {
  TripleCaptain: "קפטן משולש",
  ElevenSubs: "11 חילופים",
  CaptainAndSubDouble: "קפטן ומחליף כפולים",
  BenchScore: "ניקוד ספסל",
};
