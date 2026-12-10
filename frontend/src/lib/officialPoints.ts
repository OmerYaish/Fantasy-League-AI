// Official Sport5 matchday points and statistics per player (GET /api/players/{id}/rounds[/{round_id}]).
// Everything shown here is Sport5's own data as stored by the backend: nothing is computed, filled in or
// rounded. `null` always means "not reported", never zero.

import { sport5TimeToMs } from "./time";
import type { Round } from "./types";

export type Participation = "played" | "did_not_play" | "no_data";
export type ParticipationBasis = "reported" | "inferred_from_complete_match_sheets";
export type Completeness = "complete" | "partial" | "no_data";
export type Finality = "provisional" | "final";

/** One row of GET /api/players/{id}/rounds. */
export interface OfficialRoundSummary {
  round_id: number;
  points: number | null;
  points_reported: boolean;
  participation: Participation | null;
  participation_basis: ParticipationBasis | null;
  completeness: Completeness | null;
  finality: Finality | null;
  round_complete: boolean | null;
  captured_at: string | null;
  revision: number | null;
}

export interface OfficialRoundsResponse {
  season_id: number;
  player_id: number;
  rounds: OfficialRoundSummary[];
}

/** One statistic as the backend lists it: every catalog category, plus unknown Sport5 categories. */
export interface OfficialStat {
  key: string;
  native_key: string;
  label: string | null; // null for a category Sport5 added that we have no Hebrew label for
  unit: "count" | "minutes";
  available: boolean; // false: Sport5 did not send this category (count is then null, not 0)
  count: number | null;
  official_points: number | null; // Sport5's own points for this category
  applies_to_position: boolean;
}

/** GET /api/players/{id}/rounds/{round_id}. */
export interface OfficialRoundDetail {
  season_id: number;
  player_id: number;
  round_id: number;
  status: "captured" | "not_captured";
  points: number | null;
  points_reported: boolean;
  participation: Participation | null;
  participation_basis: ParticipationBasis | null;
  participation_evidence: string | null;
  completeness: Completeness | null;
  stats_row: "present" | "absent" | "unknown" | null;
  finality: Finality | null;
  round_complete: boolean | null;
  captured_at: string | null;
  revision: number | null;
  conflicts?: string[];
  stats: OfficialStat[];
  games: { fixture_id: number | null; team_id: number | null; has_played: boolean | null; points: number | null; stats: OfficialStat[] }[];
  category_points: { source: string; sum: number | null; equals_total: boolean } | null;
}

export type Tone = "good" | "neutral" | "warn" | "muted";

/** Backend capture times are UTC; a value without a zone is read as UTC, not as the browser's local time. */
export function utcMs(value: string | null | undefined): number | null {
  if (!value) return null;
  const ms = Date.parse(/[zZ]|[+-]\d{2}:?\d{2}$/.test(value) ? value : `${value}Z`);
  return Number.isNaN(ms) ? null : ms;
}

/**
 * The big number: Sport5's points, shown as 0 when none were reported or nothing was captured (presentation
 * only, see formatPlayerPoints; `points_reported`, `participation` and the record itself are unchanged).
 */
export function pointsView(d: Pick<OfficialRoundDetail, "status" | "points" | "points_reported">): { value: string; note: string | null } {
  if (d.status === "not_captured" || !d.points_reported || d.points === null) return { value: "0", note: null };
  return { value: String(d.points), note: null };
}

/**
 * How the player took part, only when Sport5's evidence says he played ("שיחק", started or came on). Product
 * decision: no non-participation or missing-data wording is shown (did not play, unused substitute, not in the
 * squad, unknown or conflicting participation): the label is empty and the points show 0. Presentation only:
 * `participation` and its evidence are unchanged in the data.
 */
export function participationView(
  d: Pick<OfficialRoundDetail, "status" | "participation" | "participation_basis" | "participation_evidence">,
): { label: string; detail: string | null; tone: Tone } {
  if (d.status === "not_captured" || d.participation !== "played") return { label: "", detail: null, tone: "muted" };
  const evidence = d.participation_evidence ?? "";
  const detail = evidence.includes("match_sheet_substitute_in")
    ? "נכנס כמחליף"
    : evidence.includes("match_sheet_started")
      ? "פתח בהרכב"
      : null;
  return { label: "שיחק", detail, tone: "good" };
}

export interface StatRow {
  key: string;
  label: string;
  count: string; // exact count; empty when Sport5 sent the category without a count (never invented)
  unit: "count" | "minutes";
  points: string; // Sport5's own points for the category, signed ("+5", "-1", "0"); empty when not sent
  pointsTone: "plus" | "minus" | "zero" | "unknown";
  available: boolean;
  active: boolean; // a non-zero count or points: shown in the short list
}

function signed(points: number | null): { text: string; tone: StatRow["pointsTone"] } {
  if (points === null) return { text: "", tone: "unknown" };
  if (points > 0) return { text: `+${points}`, tone: "plus" };
  if (points < 0) return { text: `−${Math.abs(points)}`, tone: "minus" };
  return { text: "0", tone: "zero" };
}

/**
 * Rows for the statistics table, in the backend's display order: only categories Sport5 actually sent with a
 * count or points (a category it did not send, or sent with neither, is left out rather than shown as missing).
 * The short list holds every category with a non-zero count or points; `all` adds the zero ones. Counts and
 * points are Sport5's, unchanged; a value it did not send stays empty, never a made-up number.
 */
export function statRows(stats: OfficialStat[], all: boolean): StatRow[] {
  return stats
    .filter((s) => s.available && (s.count !== null || s.official_points !== null))
    .map((s) => {
      const p = signed(s.official_points);
      return {
        key: s.key,
        label: s.label ?? s.native_key,
        count: s.count !== null ? String(s.count) : "",
        unit: s.unit,
        points: p.text,
        pointsTone: p.tone,
        available: true,
        active: (s.count ?? 0) !== 0 || (s.official_points ?? 0) !== 0,
      };
    })
    .filter((r) => all || r.active);
}

export interface RoundOption {
  round_id: number;
  index: number | null;
  captured: boolean;
  points: number | null;
}

/**
 * Matchdays that can be chosen: every season round that has started (by its Sport5 start time) plus any
 * round with a captured record, in season order. Rounds without a record stay selectable and say so.
 */
export function roundOptions(rounds: Round[], summaries: OfficialRoundSummary[], nowMs: number): RoundOption[] {
  const byRound = new Map(summaries.map((s) => [s.round_id, s]));
  const started = (r: Round) => {
    const start = sport5TimeToMs(r.start);
    return start !== null && start <= nowMs;
  };
  return [...rounds]
    .filter((r) => started(r) || byRound.has(r.id))
    .sort((a, b) => (a.index ?? a.id) - (b.index ?? b.id))
    .map((r) => {
      const s = byRound.get(r.id);
      return { round_id: r.id, index: r.index, captured: s !== undefined, points: s?.points_reported ? s.points : null };
    });
}

/**
 * One matchday in the official points history: Sport5's points, or why there are none. Only official
 * records are used; no reconstructed or estimated points ever fill a gap.
 */
export function historyCell(o: RoundOption): { value: string; note: string | null; spoken: string } {
  // Not captured, or no points reported: shown as 0 like any other matchday (presentation only).
  if (!o.captured || o.points === null) return { value: "0", note: null, spoken: "0 נקודות" };
  const value = o.points < 0 ? `−${Math.abs(o.points)}` : String(o.points);
  return { value, note: null, spoken: `${o.points} נקודות` };
}

/** The matchday shown first: the latest one with a captured record, else the latest started one. */
export function defaultRound(options: RoundOption[]): number | null {
  const captured = options.filter((o) => o.captured);
  const pick = captured.length ? captured[captured.length - 1] : options[options.length - 1];
  return pick ? pick.round_id : null;
}
