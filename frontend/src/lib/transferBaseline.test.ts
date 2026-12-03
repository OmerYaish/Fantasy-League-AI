import { describe, expect, it, vi } from "vitest";

import { teamApi, TeamApiError, type SavedTeamDto, type SquadDto, type TransfersDto } from "./api";
import { edit, isDirty, saveBlockers, transferSummary } from "./draft";
import { DEFAULT_RULES } from "./lineup";
import { addPlayer, removePlayer, setCaptain, swapWithStarter } from "./squad";
import { baselineOf, confirmSave, fromDto, hydrate, revert, takeServerVersion, toDto } from "./teamSync";
import { windowState, lockReason, type SquadWindowDto } from "./transferWindow";
import type { Player, Position } from "./types";

const locked: SquadDto = {
  starters: { GK: [1], DEF: [10, 11, 12, 13], MID: [20, 21, 22, 23], FWD: [30, 31] },
  bench: { GK: 2, DEF: 14, MID: 24, FWD: 32 },
  captain_id: 30,
  vice_captain_id: 20,
};
const RULES = { ...DEFAULT_RULES, budget: 200_000_000, transfersPerMatchday: 3 };

function player(id: number, position: Position): Player {
  return { id, team_id: id, position, price: 5_000_000, name: `P${id}`, shirt_number: null, image_url: null, official_points: null } as unknown as Player;
}
const POS: Record<number, Position> = {
  1: "GK", 2: "GK", 3: "GK", 10: "DEF", 11: "DEF", 12: "DEF", 13: "DEF", 14: "DEF", 15: "DEF", 20: "MID", 21: "MID", 22: "MID",
  23: "MID", 24: "MID", 26: "MID", 30: "FWD", 31: "FWD", 32: "FWD", 33: "FWD",
};
const pool = new Map(Object.entries(POS).map(([id, pos]) => [Number(id), player(Number(id), pos)]));

function replace(squad: SquadDto, out: number, inn: number): SquadDto {
  return {
    starters: Object.fromEntries(Object.entries(squad.starters).map(([k, v]) => [k, v.map((id) => (id === out ? inn : id))])) as SquadDto["starters"],
    bench: Object.fromEntries(Object.entries(squad.bench).map(([k, v]) => [k, v === out ? inn : v])) as SquadDto["bench"],
    captain_id: squad.captain_id === out ? inn : squad.captain_id,
    vice_captain_id: squad.vice_captain_id === out ? inn : squad.vice_captain_id,
  };
}
const twoTransfers = replace(replace(locked, 14, 15), 24, 26);

function team(squad: SquadDto, version = 4): SavedTeamDto {
  return { name: null, squad, version, formation: "4-4-2", created_at: "2026-11-28T10:00:00+00:00", updated_at: "2026-12-02T10:00:00+00:00", unavailable_player_ids: [] };
}

function transfers(overrides: Partial<TransfersDto> = {}): TransfersDto {
  return {
    mode: "transfers", free_per_matchday: 3, limit: 3, used: 2, remaining: 1, players_in: [15, 26], players_out: [14, 24],
    baseline: { round_id: 290, round_index: 6, locked_at: "2026-12-08T19:15:00+02:00", squad: locked }, ...overrides,
  };
}
const INITIAL: TransfersDto = { mode: "initial", free_per_matchday: 3, limit: null, used: 0, remaining: null, players_in: [], players_out: [], baseline: null };

describe("server transfer baseline", () => {
  it("hydrates the locked squad as the baseline and counts the saved squad against it", () => {
    const sync = hydrate(team(twoTransfers), pool, transfers());
    expect(sync.draft.baseline).toEqual(fromDto(locked));
    expect(isDirty(sync.draft)).toBe(false);
    const summary = transferSummary(sync.draft, RULES);
    expect(summary).toMatchObject({ mode: "transfers", count: 2, allowed: 3, exceeded: false, playersIn: [15, 26] });
  });

  it("gives the same count after a refresh or a new sign-in", () => {
    const first = transferSummary(hydrate(team(twoTransfers), pool, transfers()).draft, RULES);
    const again = transferSummary(hydrate(team(twoTransfers), pool, transfers()).draft, RULES);
    expect(again).toEqual(first);
  });

  it("is initial creation without a locked squad, whether or not a team is saved", () => {
    for (const sync of [hydrate(null, pool, INITIAL), hydrate(team(twoTransfers), pool, INITIAL), hydrate(team(twoTransfers), pool, null)]) {
      expect(sync.draft.baseline).toBeNull();
      expect(transferSummary(sync.draft, RULES).mode).toBe("initial");
      expect(saveBlockers(sync.draft, pool, RULES).some((m) => m.includes("העברות"))).toBe(false);
    }
    expect(baselineOf({ ...transfers(), mode: "initial" })).toBeNull();
  });

  it("a verified stage transition keeps the locked baseline but lifts the allowance", () => {
    const stage = transfers({ mode: "stage_transition", limit: null, remaining: null });
    const sync = hydrate(team(twoTransfers), pool, stage);
    expect(sync.draft.baseline).not.toBeNull();
    const summary = transferSummary(sync.draft, { ...RULES, transfersPerMatchday: null });
    expect(summary).toMatchObject({ mode: "transfers", count: 2, allowed: null, exceeded: false });
  });

  it("restoring a locked player gives the transfer back; captaincy and bench moves are free", () => {
    let draft = hydrate(team(twoTransfers), pool, transfers()).draft;
    let squad = removePlayer(draft.working, 15);
    const back = addPlayer(squad, { kind: "bench", position: "DEF" }, pool.get(14)!, pool, RULES);
    expect(back.ok).toBe(true);
    if (back.ok) squad = back.squad;
    draft = edit(draft, squad);
    expect(transferSummary(draft, RULES).count).toBe(1);
    const captained = setCaptain(draft.working, 21, "captain");
    expect(captained.ok).toBe(true);
    if (captained.ok) draft = edit(draft, captained.squad);
    const swapped = swapWithStarter(draft.working, 14, 13);
    expect(swapped.ok).toBe(true);
    if (swapped.ok) draft = edit(draft, swapped.squad);
    expect(transferSummary(draft, RULES).count).toBe(1);
  });

  it("blocks a fourth transfer before it reaches the server", () => {
    const four = replace(replace(twoTransfers, 32, 33), 2, 3);
    const draft = edit(hydrate(team(twoTransfers), pool, transfers()).draft, fromDto(four));
    expect(transferSummary(draft, RULES)).toMatchObject({ count: 4, exceeded: true });
    expect(saveBlockers(draft, pool, RULES).join(" ")).toMatch(/העברות/);
  });

  it("keeps the baseline through save, cancel and a conflict reload", () => {
    const sync = hydrate(team(locked, 4), pool, transfers({ used: 0, remaining: 3, players_in: [], players_out: [] }));
    const draft = edit(sync.draft, fromDto(twoTransfers));
    const saved = confirmSave(draft, team(twoTransfers, 5), transfers());
    expect(saved.draft.baseline).toEqual(fromDto(locked)); // saving never moves the baseline
    expect(transferSummary(saved.draft, RULES).count).toBe(2);
    const cancelled = revert(edit(saved.draft, fromDto(replace(twoTransfers, 32, 33))));
    expect(cancelled.working).toEqual(fromDto(twoTransfers));
    expect(cancelled.baseline).toEqual(fromDto(locked));
    expect(confirmSave(draft, team(twoTransfers, 5)).draft.baseline).toEqual(fromDto(locked)); // no transfers in reply: unchanged
    expect(takeServerVersion(saved.draft, team(locked, 6), pool).draft.baseline).toEqual(fromDto(locked));
  });

  it("surfaces the server's fourth-transfer refusal with its Hebrew message and baseline", async () => {
    const message = "ניתן לבצע עד 3 העברות למחזור. בקבוצה הזו יש 4 שחקנים חדשים לעומת הקבוצה שננעלה במחזור 6.";
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ detail: { code: "transfer_limit_exceeded", message, transfers: transfers({ used: 4 }) } }), { status: 422 }));
    const err = await teamApi.save({ squad: toDto(fromDto(twoTransfers)), expected_version: 5 }, fetchImpl).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(TeamApiError);
    const e = err as TeamApiError;
    expect([e.kind, e.message, e.details.code, e.details.transfers?.used]).toEqual(["invalid", message, "transfer_limit_exceeded", 4]);
    expect(baselineOf(e.details.transfers)).toEqual(fromDto(locked));
  });
});

describe("an unfamiliar locked reason", () => {
  it("keeps editing closed with the server's message (fail closed)", () => {
    const dto = {
      state: "locked", reason: "lock_pending", editable: false, message: "הקבוצה נעולה.",
      closes_at: null, opens_at: null, time_zone: "Asia/Jerusalem", locked_matchday: null, next_matchday: null,
    } as unknown as SquadWindowDto; // e.g. an older server's reason
    const state = windowState(dto, Date.parse("2026-12-10T09:00:00+02:00"));
    expect(state.kind).toBe("in_progress");
    expect(lockReason(state)).toBe(dto.message);
  });
});
