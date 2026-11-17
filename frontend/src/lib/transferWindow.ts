// Informational transfer-window state, derived from fixture times. Not enforcement: the server will
// own transfer permissions (Step 12C).
//
// Approved rule: a matchday's squad locks exactly 60 minutes before its earliest scheduled kickoff.
// No reopening rule has been approved yet, so after a lock the next opening time is unknown and is
// reported as such instead of being guessed.

import { sport5TimeToMs } from "./time";
import type { Fixture, Round } from "./types";

export const LOCK_MINUTES_BEFORE_FIRST_KICKOFF = 60;

/** Returns when transfers reopen after `round` locked, or null when no rule defines it. */
export type ReopeningRule = (round: MatchdaySchedule) => number | null;
export const REOPENING_RULE: ReopeningRule | null = null;

export interface MatchdaySchedule {
  roundId: number;
  index: number | null;
  firstKickoffMs: number;
  locksAtMs: number;
  complete: boolean; // every fixture of the matchday has finished
}

export type TransferWindowState =
  | { kind: "open"; closesAtMs: number; matchday: MatchdaySchedule }
  | { kind: "closed"; opensAtMs: number; lockedMatchday: MatchdaySchedule; nextMatchday: MatchdaySchedule | null }
  | { kind: "closed_reopening_unknown"; lockedMatchday: MatchdaySchedule; nextMatchday: MatchdaySchedule | null }
  | { kind: "season_over" }
  | { kind: "no_schedule" };

export function matchdaySchedules(rounds: Round[], fixtures: Fixture[]): MatchdaySchedule[] {
  const byRound = new Map<number, Fixture[]>();
  for (const f of fixtures) byRound.set(f.round_id, [...(byRound.get(f.round_id) ?? []), f]);
  const schedules: MatchdaySchedule[] = [];
  for (const round of rounds) {
    const roundFixtures = byRound.get(round.id) ?? [];
    const kickoffs = roundFixtures.map((f) => sport5TimeToMs(f.kickoff)).filter((ms): ms is number => ms !== null);
    if (kickoffs.length === 0) continue; // no scheduled fixtures yet: cannot derive a deadline
    const firstKickoffMs = Math.min(...kickoffs);
    schedules.push({
      roundId: round.id,
      index: round.index,
      firstKickoffMs,
      locksAtMs: firstKickoffMs - LOCK_MINUTES_BEFORE_FIRST_KICKOFF * 60_000,
      complete: roundFixtures.every((f) => f.is_finished),
    });
  }
  return schedules.sort((a, b) => a.firstKickoffMs - b.firstKickoffMs);
}

/**
 * Hebrew reason the UI must not allow squad changes, or null. Only known locks count: a matchday in
 * progress, a known closed window, or the end of the season. When the reopening time is unknown
 * after a completed matchday, local drafting stays possible but is labelled as unofficial.
 */
export function knownLockReason(state: TransferWindowState): string | null {
  const label = (s: MatchdaySchedule) => (s.index ? `מחזור ${s.index}` : "המחזור");
  switch (state.kind) {
    case "closed":
      return `חלון ההעברות סגור (${label(state.lockedMatchday)} ננעל).`;
    case "closed_reopening_unknown":
      return state.lockedMatchday.complete ? null : `${label(state.lockedMatchday)} בעיצומו, ולכן הקבוצה נעולה לעריכה.`;
    case "season_over":
      return "העונה הסתיימה.";
    default:
      return null;
  }
}

export function transferWindowState(
  schedules: MatchdaySchedule[],
  nowMs: number,
  reopening: ReopeningRule | null = REOPENING_RULE,
): TransferWindowState {
  if (schedules.length === 0) return { kind: "no_schedule" };
  const next = schedules.find((s) => s.locksAtMs > nowMs) ?? null;
  const locked = [...schedules].reverse().find((s) => s.locksAtMs <= nowMs) ?? null;

  if (locked === null) {
    // Before the first matchday: the initial squad can be built until the first lock.
    return { kind: "open", closesAtMs: next!.locksAtMs, matchday: next! };
  }
  if (next === null && locked.complete) return { kind: "season_over" };

  const opensAtMs = reopening ? reopening(locked) : null;
  if (opensAtMs === null) return { kind: "closed_reopening_unknown", lockedMatchday: locked, nextMatchday: next };
  if (nowMs < opensAtMs) return { kind: "closed", opensAtMs, lockedMatchday: locked, nextMatchday: next };
  if (next === null) return { kind: "season_over" };
  return { kind: "open", closesAtMs: next.locksAtMs, matchday: next };
}
