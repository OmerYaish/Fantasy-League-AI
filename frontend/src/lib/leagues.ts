// League models and pure helpers. There is no league backend yet: these types describe the data a
// future API is expected to return, and nothing here invents leagues, members, codes or points.

export type LeagueType = "private" | "public";

export const LEAGUE_TYPE_LABEL: Record<LeagueType, string> = {
  private: "ליגה פרטית",
  public: "ליגה ציבורית",
};

export const LEAGUE_TYPE_HINT: Record<LeagueType, string> = {
  private: "הצטרפות באמצעות קוד הזמנה בלבד",
  public: "פתוחה לכל משתמשי המשחק",
};

export interface League {
  id: string;
  name: string;
  description: string | null;
  type: LeagueType;
  participant_count: number;
}

/** The signed-in user's membership in a league, as the future API will report it. */
export interface LeagueMembership {
  league: League;
  team_name: string;
  rank: number | null; // null until the league has standings
}

export interface StandingEntry {
  team_id: string;
  team_name: string;
  manager_name: string | null;
  total_points: number | null;
  round_points: Record<number, number | null>; // Sport5 round id -> points in that matchday
  is_current_user: boolean; // false when the user's identity is not known
}

export interface LeagueStandings {
  league_id: string;
  entries: StandingEntry[];
}

/** Where league data would come from. Without accounts and persistence it is unavailable. */
export type LeagueDataState<T> = { status: "unavailable"; reason: string } | { status: "ready"; data: T };

// ---- Create-league form ---------------------------------------------------------------------

export const NAME_MIN = 3;
export const NAME_MAX = 40;
export const DESCRIPTION_MAX = 200;

export interface LeagueDraft {
  name: string;
  description: string;
  type: LeagueType;
}

export const EMPTY_DRAFT: LeagueDraft = { name: "", description: "", type: "private" };

export type DraftErrors = Partial<Record<"name" | "description", string>>;

// Control characters and bidi overrides (which could reorder how a name is displayed to others).
const CONTROL_CHARS = /[\u0000-\u001f\u007f-\u009f‪-‮⁦-⁩]/;
const HAS_LETTER_OR_DIGIT = /[\p{L}\p{N}]/u;

/** Trims and collapses runs of whitespace, so "  ליגת   חברים " becomes "ליגת חברים". */
export function normalizeText(value: string): string {
  return value.replace(/\s+/g, " ").trim();
}

/** Length as the user sees it (code points, so emoji and combined letters are not double-counted). */
export const visibleLength = (value: string) => [...value].length;

export function validateLeagueDraft(draft: LeagueDraft): DraftErrors {
  const errors: DraftErrors = {};
  const name = normalizeText(draft.name);
  if (!name) errors.name = "יש להזין שם לליגה.";
  else if (CONTROL_CHARS.test(draft.name)) errors.name = "השם מכיל תווים שאינם נתמכים.";
  else if (!HAS_LETTER_OR_DIGIT.test(name)) errors.name = "השם חייב לכלול לפחות אות או ספרה.";
  else if (visibleLength(name) < NAME_MIN) errors.name = `השם צריך לכלול לפחות ${NAME_MIN} תווים.`;
  else if (visibleLength(name) > NAME_MAX) errors.name = `השם יכול לכלול עד ${NAME_MAX} תווים.`;

  const description = normalizeText(draft.description);
  if (CONTROL_CHARS.test(draft.description.replace(/[\n\r\t]/g, " "))) errors.description = "התיאור מכיל תווים שאינם נתמכים.";
  else if (visibleLength(description) > DESCRIPTION_MAX) errors.description = `התיאור יכול לכלול עד ${DESCRIPTION_MAX} תווים.`;
  return errors;
}

export const isDraftValid = (draft: LeagueDraft) => Object.keys(validateLeagueDraft(draft)).length === 0;

// ---- Join-league form -----------------------------------------------------------------------
// The invitation-code format is not defined yet (no backend). This only checks a plausible shape:
// Latin letters and digits; spaces and hyphens are ignored, letters are upper-cased.

export const CODE_MIN = 6;
export const CODE_MAX = 12;

export function normalizeInviteCode(value: string): string {
  return value.replace(/[\s-]+/g, "").toUpperCase();
}

/** A Hebrew error, or null when the code has a plausible shape (which says nothing about whether it exists). */
export function validateInviteCode(value: string): string | null {
  const code = normalizeInviteCode(value);
  if (!code) return "יש להזין קוד הזמנה.";
  if (!/^[A-Z0-9]+$/.test(code)) return "קוד ההזמנה יכול לכלול אותיות באנגלית וספרות בלבד.";
  if (code.length < CODE_MIN || code.length > CODE_MAX) return `קוד ההזמנה צריך לכלול בין ${CODE_MIN} ל־${CODE_MAX} תווים.`;
  return null;
}

// ---- Standings ------------------------------------------------------------------------------

export type StandingsView = { kind: "overall" } | { kind: "round"; roundId: number };

export interface RankedEntry {
  position: number | null; // shared by ties (1, 2, 2, 4); null without points
  tied: boolean;
  points: number | null;
  entry: StandingEntry;
}

export function pointsFor(entry: StandingEntry, view: StandingsView): number | null {
  return view.kind === "overall" ? entry.total_points : (entry.round_points[view.roundId] ?? null);
}

/** Highest points first; teams without points last and unranked. Never fills in a missing score. */
export function rankStandings(entries: StandingEntry[], view: StandingsView): RankedEntry[] {
  const rows = entries.map((entry) => ({ entry, points: pointsFor(entry, view) }));
  rows.sort((a, b) => {
    if (a.points === null || b.points === null) return a.points === null ? (b.points === null ? 0 : 1) : -1;
    return b.points - a.points;
  });
  return rows.map((row) => {
    if (row.points === null) return { ...row, position: null, tied: false };
    const first = rows.findIndex((r) => r.points === row.points);
    const tied = rows.filter((r) => r.points === row.points).length > 1;
    return { ...row, position: first + 1, tied };
  });
}

export type StandingsStatus = "unavailable" | "empty" | "ready";

export function standingsStatus(state: LeagueDataState<LeagueStandings>): StandingsStatus {
  if (state.status === "unavailable") return "unavailable";
  return state.data.entries.length ? "ready" : "empty";
}

// ---- Hebrew wording (numbers stay in reading order inside RTL text) ------------------------

export function participantsLabel(count: number): string {
  if (count === 0) return "אין משתתפים";
  if (count === 1) return "משתתף אחד";
  return `${count} משתתפים`;
}

/** "מקום 3 מתוך 12": words keep the meaning unambiguous in RTL, unlike a bare "3 / 12". */
export function positionLabel(rank: number | null, total: number): string {
  if (rank === null) return "טרם דורג";
  return `מקום ${rank} מתוך ${total}`;
}

/**
 * "3", or "=3" for a shared position. In RTL text a leading "=" would be drawn after the digits
 * ("3="), so callers render this inside a dir="ltr" element.
 */
export function positionText(row: RankedEntry): string {
  if (row.position === null) return "—";
  return row.tied ? `=${row.position}` : String(row.position);
}
