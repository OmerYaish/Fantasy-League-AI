// Shared league form validation and Hebrew presentation helpers.

export type LeagueType = "private";

export const LEAGUE_TYPE_LABEL: Record<LeagueType, string> = {
  private: "ליגה פרטית",
};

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

/** Unicode code points, matching the backend's length limits. */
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
// Matches the backend's 60-bit, unambiguous invitation codes.
export const CODE_MIN = 12;
export const CODE_MAX = 12;

export function normalizeInviteCode(value: string): string {
  return value.replace(/[\s-]+/g, "").toUpperCase();
}

/** Format validation only; the server decides whether the invitation grants membership. */
export function validateInviteCode(value: string): string | null {
  const code = normalizeInviteCode(value);
  if (!code) return "יש להזין קוד הזמנה.";
  if (!/^[0123456789ABCDEFGHJKMNPQRSTVWXYZ]+$/.test(code)) return "קוד ההזמנה מכיל תווים שאינם נתמכים.";
  if (code.length !== CODE_MAX) return "קוד ההזמנה צריך לכלול 12 תווים.";
  return null;
}

// ---- Hebrew wording (numbers stay in reading order inside RTL text) ------------------------

export function participantsLabel(count: number): string {
  if (count === 0) return "אין משתתפים";
  if (count === 1) return "משתתף אחד";
  return `${count} משתתפים`;
}
