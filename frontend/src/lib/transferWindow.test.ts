import { describe, expect, it } from "vitest";

import { lockLeadMinutes, lockReason, nextRefreshMs, windowState, type SquadWindowDto } from "./transferWindow";

const md6 = { round_id: 290, index: 6, first_kickoff: "2026-12-08T19:45:00+02:00", locks_at: "2026-12-08T19:15:00+02:00", completed_at: null, reopens_at: null };
const md5 = { round_id: 289, index: 5, first_kickoff: "2026-11-24T19:45:00+02:00", locks_at: "2026-11-24T19:15:00+02:00", completed_at: "2026-11-26T00:13:40+02:00", reopens_at: "2026-11-27T08:00:00+02:00" };

function dto(overrides: Partial<SquadWindowDto>): SquadWindowDto {
  return { state: "open", reason: "open", editable: true, message: "חלון ההעברות פתוח.", closes_at: md6.locks_at, opens_at: null, time_zone: "Asia/Jerusalem", locked_matchday: md5, next_matchday: md6, ...overrides };
}

const at = (iso: string) => Date.parse(iso);

describe("server squad window", () => {
  it("open until the server's closing time", () => {
    const state = windowState(dto({}), at("2026-12-02T20:00:00+02:00"));
    expect(state).toMatchObject({ kind: "open", closesAtMs: at("2026-12-08T19:15:00+02:00"), matchday: { index: 6 } });
    expect(lockReason(state)).toBeNull();
  });

  it("locks locally the moment the closing time passes, before the server is asked again", () => {
    const state = windowState(dto({}), at("2026-12-08T19:15:00+02:00"));
    expect(state.kind).toBe("in_progress");
    expect(lockReason(state)).toContain("מחזור 6");
  });

  it("shows a known reopening time and the server's reason", () => {
    const state = windowState(dto({ state: "locked", reason: "awaiting_reopen", editable: false, message: "מחזור 5 הסתיים.", closes_at: null, opens_at: md5.reopens_at }), at("2026-11-26T12:00:00+02:00"));
    expect(state).toMatchObject({ kind: "closed", opensAtMs: at("2026-11-27T08:00:00+02:00") });
    expect(lockReason(state)).toBe("מחזור 5 הסתיים.");
  });

  it("a matchday in progress has no promised reopening", () => {
    const state = windowState(dto({ state: "locked", reason: "matchday_in_progress", editable: false, message: "מחזור 6 בעיצומו.", closes_at: null }), at("2026-12-09T21:00:00+02:00"));
    expect(state.kind).toBe("in_progress");
    expect(lockReason(state)).toBe("מחזור 6 בעיצומו.");
  });

  it("fails closed when the window is unknown or inconsistent", () => {
    for (const state of [
      windowState(null, Date.now()),
      windowState(dto({ state: "unavailable", reason: "schedule_unavailable", editable: false, message: "לא ניתן לאמת", closes_at: null }), Date.now()),
      windowState(dto({ closes_at: null }), Date.now()),
      windowState(dto({ editable: false }), Date.now()),
    ]) {
      expect(state.kind).toBe("unavailable");
      expect(lockReason(state)).toMatch(/[א-ת]/);
    }
    expect(lockReason({ kind: "loading" })).not.toBeNull();
    expect(windowState(dto({ state: "season_over", reason: "season_over", editable: false, message: "העונה הסתיימה." }), Date.now()).kind).toBe("season_over");
  });

  it("refreshes right after the next transition, otherwise every minute", () => {
    const now = at("2026-12-08T19:10:00+02:00");
    expect(nextRefreshMs(windowState(dto({}), now), now)).toBe(5 * 60_000 + 1_000);
    expect(nextRefreshMs({ kind: "unavailable", message: "x" }, now)).toBe(60_000);
    const far = at("2026-12-02T20:00:00+02:00");
    expect(nextRefreshMs(windowState(dto({}), far), far)).toBe(600_000);
  });

  it("derives the lock lead from the server's own times, never a client constant", () => {
    const state = windowState(dto({}), at("2026-12-02T20:00:00+02:00"));
    expect(state.kind === "open" && lockLeadMinutes(state.matchday)).toBe(30);
    expect(lockLeadMinutes(null)).toBeNull();
    expect(lockLeadMinutes({ roundId: 1, index: 1, locksAtMs: 10, firstKickoffMs: null })).toBeNull();
  });
});
