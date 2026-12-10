// The My Team header's two scoring figures ("נקודות במחזור" and the season total), from the signed-in user's
// stored matchday results (GET /api/me/results, computed on the server from Sport5's official player points
// and each matchday's squad entry). Totals are shown exactly as stored: nothing is recomputed here, and a
// missing or unscored matchday is never replaced by a zero. Only the fields this page reads are typed; the
// response carries more (player lines, substitutions). The pitch cards read the stored captaincy decision
// (lib/pitchPoints.ts), never recomputing it.

export type ResultStatus = "final" | "provisional" | "incomplete";

export interface MatchdayResultDto {
  round_id: number;
  round_index: number | null;
  status: ResultStatus;
  total: number | null;
  /** The player whose points were doubled (the captain, or the vice-captain when the captain did not play);
   * null when nobody's were, and always null in an incomplete result. Optional: older responses lack it. */
  effective_captain_id?: number | null;
}

/**
 * Where a scheduled matchday stands for this user (server-side, from the fixture schedule and the per-round
 * squad resolution). Only `awaiting_score` is overdue: a completed matchday the user took part in that has no
 * stored result yet. `not_entered` (e.g. before the team's first save) is never counted or pending.
 */
export type MatchdayState = "scored" | "upcoming" | "not_entered" | "in_progress" | "awaiting_score";

export interface MatchdayStatusDto {
  round_id: number;
  round_index: number | null;
  state: MatchdayState;
  entered: boolean;
  entry_round_id: number | null;
  locks_at: string | null;
  completed_at: string | null;
}

export interface MatchdayResultsResponse {
  season_id: number;
  server_time?: string;
  results: MatchdayResultDto[];
  matchdays?: MatchdayStatusDto[] | null; // null: the schedule could not be verified (nothing is claimed pending)
}

/**
 * What the header says about a stored result's status. A provisional and a final total are shown alike: My Team
 * does not label scores as provisional (the stored status and revisions are unchanged, and a correction simply
 * replaces the figure). Missing data is still named.
 */
const STATUS_LABEL: Record<ResultStatus, string | null> = { final: null, provisional: null, incomplete: "חסרים נתונים" };

/** A matchday that counts for the header: scored, or taken part in and still waiting (never one not entered). */
export type MatchdayRow =
  | { round_id: number; round_index: number | null; kind: "scored"; result: MatchdayResultDto }
  | { round_id: number; round_index: number | null; kind: "awaiting_score" }
  | { round_id: number; round_index: number | null; kind: "in_progress" };

const order = (r: { round_id: number; round_index: number | null }) => r.round_index ?? r.round_id;

/** Stored results plus the locked matchdays the team takes part in that have no result yet, in season order. */
export function matchdayRows(results: MatchdayResultDto[], matchdays: MatchdayStatusDto[] | null = null): MatchdayRow[] {
  const scored = new Set(results.map((r) => r.round_id));
  const rows: MatchdayRow[] = results.map((r) => ({ round_id: r.round_id, round_index: r.round_index, kind: "scored", result: r }));
  for (const m of matchdays ?? []) {
    if (scored.has(m.round_id)) continue;
    if (m.state === "awaiting_score") rows.push({ round_id: m.round_id, round_index: m.round_index, kind: "awaiting_score" });
    if (m.state === "in_progress") rows.push({ round_id: m.round_id, round_index: m.round_index, kind: "in_progress" });
  }
  return rows.sort((a, b) => order(a) - order(b));
}

/**
 * The season total as far as it is known. Only matchdays the team takes part in count (the server stores no
 * result, and reports `not_entered`, for a matchday without a squad entry, so no participation is assumed).
 * A result with a total counts. Never read as zero but named instead, making the sum partial: an incomplete
 * result (total null, `pending`) and a completed matchday whose score has not been calculated (`awaiting`).
 * A matchday in progress or still to come is neither.
 */
export type SeasonTotal =
  | { kind: "none" } // nothing scored or waiting
  | { kind: "pending"; pending: (number | null)[]; awaiting: (number | null)[] } // waiting, nothing has a total yet
  | { kind: "complete" | "partial"; points: number; counted: number; pending: (number | null)[]; awaiting: (number | null)[]; provisional: boolean };

export function seasonTotal(results: MatchdayResultDto[], matchdays: MatchdayStatusDto[] | null = null): SeasonTotal {
  const rows = matchdayRows(results, matchdays);
  const known = rows.flatMap((r) => (r.kind === "scored" && r.result.total !== null ? [r.result] : []));
  const pending = rows.filter((r) => r.kind === "scored" && r.result.total === null).map((r) => r.round_index);
  const awaiting = rows.filter((r) => r.kind === "awaiting_score").map((r) => r.round_index);
  if (known.length === 0) return pending.length || awaiting.length ? { kind: "pending", pending, awaiting } : { kind: "none" };
  return {
    kind: pending.length || awaiting.length ? "partial" : "complete",
    points: known.reduce((sum, r) => sum + (r.total as number), 0),
    counted: known.length,
    pending,
    awaiting,
    provisional: known.some((r) => r.status !== "final"),
  };
}

function matchdays(indexes: (number | null)[]): string {
  const known = indexes.filter((i): i is number => i !== null);
  if (known.length !== indexes.length || known.length === 0) return indexes.length === 1 ? "מחזור אחד" : `${indexes.length} מחזורים`;
  return known.length === 1 ? `מחזור ${known[0]}` : `מחזורים ${known.join(", ")}`;
}

const waits = (indexes: (number | null)[], what: string) => `${matchdays(indexes)} ${indexes.length === 1 ? "ממתין" : "ממתינים"} ${what}`;

/** The season figure and what qualifies it ("—" when nothing is known; a note whenever matchdays are missing). */
export function seasonTotalView(t: SeasonTotal): { value: number | null; note: string | null } {
  if (t.kind === "none") return { value: null, note: null };
  if (t.kind === "pending") {
    const parts = [];
    if (t.pending.length) parts.push(`ממתין לנתונים: ${matchdays(t.pending)}`);
    if (t.awaiting.length) parts.push(`ממתין לחישוב: ${matchdays(t.awaiting)}`);
    return { value: null, note: parts.join(" · ") };
  }
  const parts: string[] = [];
  if (t.kind === "partial") {
    const why = [];
    if (t.pending.length) why.push(waits(t.pending, "לנתונים"));
    if (t.awaiting.length) why.push(waits(t.awaiting, "לחישוב"));
    parts.push(`חלקי: ${why.join(", ")}`);
  }
  return { value: t.points, note: parts.length ? parts.join(" · ") : null };
}

/** What the header's season total covers: how many matchdays have a total in it (none when nothing does). */
export function seasonHint(t: SeasonTotal | undefined): string | undefined {
  if (!t || (t.kind !== "complete" && t.kind !== "partial")) return undefined;
  return t.counted === 1 ? "מחזור אחד" : `${t.counted} מחזורים`;
}

/** What the header's matchday figure refers to, or why it is empty. */
export function rowHint(row: MatchdayRow): string {
  const label = `מחזור ${row.round_index ?? "—"}`;
  if (row.kind === "awaiting_score") return `${label} · ממתין לחישוב`;
  if (row.kind === "in_progress") return `${label} · בעיצומו`;
  const status = STATUS_LABEL[row.result.status];
  return status ? `${label} · ${status}` : label;
}

/**
 * Header figures: the latest matchday the team takes part in that has locked, with its own total (null while
 * it is in progress, awaiting scoring or incomplete), kept apart from the season total.
 */
export function headerFigures(
  results: MatchdayResultDto[],
  matchdays: MatchdayStatusDto[] | null = null,
): { latest: MatchdayRow | null; matchdayPoints: number | null; season: SeasonTotal } {
  const rows = matchdayRows(results, matchdays);
  const latest = rows.length ? rows[rows.length - 1] : null;
  return { latest, matchdayPoints: latest?.kind === "scored" ? latest.result.total : null, season: seasonTotal(results, matchdays) };
}
