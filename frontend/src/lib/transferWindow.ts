// Squad-editing window. The server is authoritative (GET /api/transfer-window, PUT /api/me/team enforces
// it); this module only turns its answer into UI state.
//
// Rules (computed on the server, Asia/Jerusalem), following Sport5's Fantasy Champions League:
// - a matchday locks at Sport5's deadline, half an hour before its earliest scheduled kickoff, and stays
//   locked throughout. The client never assumes that lead time: it shows the server's lock time and derives
//   the lead from the server's own kickoff and lock times;
// - the one approved exception to Sport5: editing reopens at 08:00 (Sport5: 11:00) on the day after the
//   matchday's last match actually finished, once every match is confirmed final; never after the next
//   matchday's lock.
// The client adds one fail-closed step: once the server's closing time has passed, the page locks
// without waiting for the next refresh.

/** The approved exception to Sport5's 11:00 reopening (documentation only; the server decides). */
export const REOPEN_LOCAL_TIME = "08:00";
export const SPORT5_REOPEN_LOCAL_TIME = "11:00";

/** One matchday as the server reports it (ISO times with offset). */
export interface WindowMatchdayDto {
  round_id: number;
  index: number | null;
  first_kickoff: string;
  locks_at: string;
  completed_at: string | null;
  reopens_at: string | null;
}

export interface SquadWindowDto {
  state: "open" | "locked" | "season_over" | "unavailable";
  // lock_pending: the previous matchday's squads are still being recorded; saving reopens once they are
  reason: "open" | "matchday_in_progress" | "awaiting_reopen" | "lock_pending" | "season_over" | "schedule_unavailable";
  editable: boolean;
  message: string;
  closes_at: string | null;
  opens_at: string | null;
  time_zone: string;
  locked_matchday: WindowMatchdayDto | null;
  next_matchday: WindowMatchdayDto | null;
}

export interface MatchdaySchedule {
  roundId: number;
  index: number | null;
  locksAtMs: number;
  firstKickoffMs: number | null;
}

export type TransferWindowState =
  | { kind: "loading" }
  | { kind: "open"; closesAtMs: number; matchday: MatchdaySchedule | null }
  | { kind: "in_progress"; lockedMatchday: MatchdaySchedule | null; nextMatchday: MatchdaySchedule | null; message: string }
  | { kind: "closed"; opensAtMs: number | null; lockedMatchday: MatchdaySchedule | null; nextMatchday: MatchdaySchedule | null; message: string }
  | { kind: "pending"; message: string } // the previous lock is still recording squads: refresh soon
  | { kind: "season_over"; message: string }
  | { kind: "unavailable"; message: string };

const UNAVAILABLE = "לא ניתן לאמת כרגע את מועדי הנעילה, ולכן עריכת הקבוצה חסומה זמנית.";

function ms(value: string | null | undefined): number | null {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? null : parsed;
}

function schedule(m: WindowMatchdayDto | null): MatchdaySchedule | null {
  const locksAtMs = ms(m?.locks_at);
  return m && locksAtMs !== null ? { roundId: m.round_id, index: m.index, locksAtMs, firstKickoffMs: ms(m.first_kickoff) } : null;
}

/** Minutes between the server's lock time and the matchday's first kickoff, or null when unknown. */
export function lockLeadMinutes(m: MatchdaySchedule | null): number | null {
  if (!m || m.firstKickoffMs === null || m.firstKickoffMs <= m.locksAtMs) return null;
  return Math.round((m.firstKickoffMs - m.locksAtMs) / 60_000);
}

function label(m: MatchdaySchedule | null): string {
  return m?.index ? `מחזור ${m.index}` : "המחזור";
}

/** The server's window as UI state at `nowMs`. Anything unexpected fails closed. */
export function windowState(dto: SquadWindowDto | null, nowMs: number): TransferWindowState {
  if (dto === null) return { kind: "unavailable", message: UNAVAILABLE };
  const lockedMatchday = schedule(dto.locked_matchday);
  const nextMatchday = schedule(dto.next_matchday);
  switch (dto.state) {
    case "open": {
      const closesAtMs = ms(dto.closes_at);
      if (!dto.editable || closesAtMs === null) return { kind: "unavailable", message: UNAVAILABLE };
      if (nowMs >= closesAtMs) {
        // The lock passed since the server answered: locked until the server says otherwise.
        return { kind: "in_progress", lockedMatchday: nextMatchday, nextMatchday: null, message: `${label(nextMatchday)} ננעל, ולכן הקבוצה נעולה לעריכה.` };
      }
      return { kind: "open", closesAtMs, matchday: nextMatchday };
    }
    case "locked":
      if (dto.reason === "lock_pending") return { kind: "pending", message: dto.message };
      if (dto.reason === "awaiting_reopen") {
        return { kind: "closed", opensAtMs: ms(dto.opens_at), lockedMatchday, nextMatchday, message: dto.message };
      }
      return { kind: "in_progress", lockedMatchday, nextMatchday, message: dto.message };
    case "season_over":
      return { kind: "season_over", message: dto.message };
    default:
      return { kind: "unavailable", message: dto.message || UNAVAILABLE };
  }
}

/** Hebrew reason the squad cannot be edited now, or null when it can. */
export function lockReason(state: TransferWindowState): string | null {
  switch (state.kind) {
    case "open":
      return null;
    case "loading":
      return "טוען את מצב חלון ההעברות…";
    default:
      return state.message;
  }
}

/** When the page should ask the server again: at the next known transition (plus a second), else in a minute. */
export function nextRefreshMs(state: TransferWindowState, nowMs: number): number {
  const target = state.kind === "open" ? state.closesAtMs : state.kind === "closed" ? state.opensAtMs : null;
  const fallback = 60_000;
  if (target === null) return fallback;
  return Math.max(1_000, Math.min(fallback * 10, target - nowMs + 1_000));
}
