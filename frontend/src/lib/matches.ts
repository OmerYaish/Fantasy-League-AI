// Pure helpers for the Matches page. Times are Sport5 wall-clock values in Israel time (lib/time.ts).

import { SPORT5_TIME_ZONE, sport5TimeToMs } from "./time";
import type { Fixture, MatchPlayer, Round } from "./types";

export const FINISHED_STATUS_CODE = 6;
export const SCHEDULED_STATUS_CODE = 1;

/**
 * What the data supports saying about a match. Sport5 has only been seen sending "scheduled" (1) and
 * "finished" (6), so no live state is shown: a match whose kickoff has passed without a result is
 * "awaiting" (its result has not been synchronized), never "live".
 */
export type MatchStatus = "finished" | "awaiting" | "upcoming" | "unscheduled" | "unknown";

export function matchStatus(fixture: Fixture, nowMs: number | null): MatchStatus {
  if (fixture.is_finished) return "finished";
  if (fixture.status_code !== null && fixture.status_code !== SCHEDULED_STATUS_CODE) return "unknown";
  const kickoff = sport5TimeToMs(fixture.kickoff);
  if (kickoff === null) return "unscheduled";
  if (nowMs === null) return "upcoming"; // before the clock is known (server render)
  return kickoff <= nowMs ? "awaiting" : "upcoming";
}

export const STATUS_LABEL: Record<MatchStatus, string> = {
  finished: "הסתיים",
  awaiting: "ממתין לתוצאה",
  upcoming: "טרם החל",
  unscheduled: "מועד לא נקבע",
  unknown: "מצב לא ידוע",
};

const dayKeyFormat = new Intl.DateTimeFormat("en-CA", { timeZone: SPORT5_TIME_ZONE, year: "numeric", month: "2-digit", day: "2-digit" });
const dayLabelFormat = new Intl.DateTimeFormat("he-IL", { timeZone: SPORT5_TIME_ZONE, weekday: "long", day: "numeric", month: "long" });
const shortDateFormat = new Intl.DateTimeFormat("he-IL", { timeZone: SPORT5_TIME_ZONE, day: "numeric", month: "numeric" });
const timeFormat = new Intl.DateTimeFormat("he-IL", { timeZone: SPORT5_TIME_ZONE, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

export const formatKickoffTime = (ms: number) => timeFormat.format(new Date(ms));
export const formatShortDate = (ms: number) => shortDateFormat.format(new Date(ms));

export interface DateGroup {
  key: string; // YYYY-MM-DD in Israel time, or "unscheduled"
  label: string;
  fixtures: Fixture[];
}

/** Fixtures grouped by Israel calendar date, in kickoff order; fixtures without a kickoff go last. */
export function groupByDate(fixtures: Fixture[]): DateGroup[] {
  const groups = new Map<string, DateGroup>();
  const sorted = [...fixtures].sort((a, b) => {
    const ka = sport5TimeToMs(a.kickoff) ?? Infinity;
    const kb = sport5TimeToMs(b.kickoff) ?? Infinity;
    return ka - kb || a.id - b.id;
  });
  for (const f of sorted) {
    const ms = sport5TimeToMs(f.kickoff);
    const key = ms === null ? "unscheduled" : dayKeyFormat.format(new Date(ms));
    if (!groups.has(key)) {
      groups.set(key, { key, label: ms === null ? "מועד טרם נקבע" : dayLabelFormat.format(new Date(ms)), fixtures: [] });
    }
    groups.get(key)!.fixtures.push(f);
  }
  return [...groups.values()];
}

/** "24.11–25.11" from the matchday's own kickoffs, falling back to the round's start and end. */
export function matchdayDateRange(round: Round | undefined, fixtures: Fixture[]): string | null {
  const kickoffs = fixtures.map((f) => sport5TimeToMs(f.kickoff)).filter((ms): ms is number => ms !== null);
  const first = kickoffs.length ? Math.min(...kickoffs) : sport5TimeToMs(round?.start);
  const last = kickoffs.length ? Math.max(...kickoffs) : sport5TimeToMs(round?.end);
  if (first === null) return null;
  const a = formatShortDate(first);
  const b = last === null ? a : formatShortDate(last);
  return a === b ? a : `${a}–${b}`;
}

/** Sport5's round order; never a hardcoded round id. */
export function orderedRounds(rounds: Round[]): Round[] {
  return [...rounds].sort((a, b) => (a.index ?? Infinity) - (b.index ?? Infinity) || a.id - b.id);
}

export interface ScorerLine {
  player: MatchPlayer;
  count: number | null; // null: scored, but how many is unknown
  ownGoal: boolean;
}

/**
 * Goals credited to a team: its own scorers, then own goals by the opponent's players. A null goal
 * count is listed (the backend gives null only for a goal whose count it cannot recover).
 */
export function scorersFor(teamId: number, players: MatchPlayer[]): ScorerLine[] {
  const own = players
    .filter((p) => p.team_id === teamId && (p.goals === null || p.goals > 0))
    .map((p) => ({ player: p, count: p.goals, ownGoal: false }));
  const gifts = players
    .filter((p) => p.team_id !== null && p.team_id !== teamId && (p.own_goals ?? 0) > 0)
    .map((p) => ({ player: p, count: p.own_goals, ownGoal: true }));
  return [...own, ...gifts];
}
