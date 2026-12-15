import { describe, expect, it, vi } from "vitest";

import { teamApi, TeamApiError, type SavedTeamDto, type SquadDto } from "./api";
import { edit, initialDraft, isDirty, transferSummary } from "./draft";
import { DEFAULT_RULES, EMPTY_SQUAD } from "./lineup";
import { addPlayer, setCaptain } from "./squad";
import {
  adoptGuestDraft,
  clearGuestDraft,
  confirmSave,
  fromDto,
  GUEST_DRAFT_KEY,
  hydrate,
  readGuestDraft,
  revert,
  storeGuestDraft,
  takeServerVersion,
  toDto,
} from "./teamSync";
import type { Player, Position } from "./types";

const dto: SquadDto = {
  starters: { GK: [1], DEF: [10, 11, 12, 13], MID: [20, 21, 22, 23], FWD: [30, 31] },
  bench: { GK: 2, DEF: 14, MID: 24, FWD: 32 },
  captain_id: 30,
  vice_captain_id: 20,
};

function player(id: number, position: Position, team_id = id, price = 5_000_000): Player {
  return { id, team_id, position, price, name: `P${id}`, shirt_number: null, image_url: null, official_points: null } as unknown as Player;
}

const POS: Record<number, Position> = { 1: "GK", 2: "GK", 10: "DEF", 11: "DEF", 12: "DEF", 13: "DEF", 14: "DEF", 20: "MID", 21: "MID", 22: "MID", 23: "MID", 24: "MID", 30: "FWD", 31: "FWD", 32: "FWD", 40: "MID" };
const pool = new Map(Object.entries(POS).map(([id, pos]) => [Number(id), player(Number(id), pos)]));

function team(overrides: Partial<SavedTeamDto> = {}): SavedTeamDto {
  return { name: null, squad: dto, version: 3, formation: "4-4-2", created_at: "2026-12-01T10:00:00+00:00", updated_at: "2026-12-02T10:00:00+00:00", unavailable_player_ids: [], ...overrides };
}

class MemoryStorage {
  data = new Map<string, string>();
  getItem = (k: string) => this.data.get(k) ?? null;
  setItem = (k: string, v: string) => void this.data.set(k, v);
  removeItem = (k: string) => void this.data.delete(k);
}

function respond(status: number, body?: unknown) {
  return vi.fn<(input: string, init?: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
}

describe("canonical squad format", () => {
  it("round-trips between the page and the server", () => {
    expect(toDto(fromDto(dto))).toEqual(dto);
    expect(fromDto(dto).captainId).toBe(30);
  });
});

describe("loading the saved team", () => {
  it("starts empty when there is no saved team", () => {
    const sync = hydrate(null, pool);
    expect(sync.version).toBeNull();
    expect(sync.draft).toEqual({ baseline: null, saved: EMPTY_SQUAD, working: EMPTY_SQUAD });
  });

  it("hydrates saved and working from the server, with no transfer baseline", () => {
    const sync = hydrate(team(), pool);
    expect(sync.version).toBe(3);
    expect(sync.draft.saved).toEqual(fromDto(dto));
    expect(sync.draft.working).toEqual(sync.draft.saved);
    expect(sync.draft.baseline).toBeNull();
    expect(isDirty(sync.draft)).toBe(false);
    // The saved squad is not passed off as a locked matchday: transfers stay uncounted.
    expect(transferSummary(sync.draft, { ...DEFAULT_RULES, transfersPerMatchday: 3 }).mode).toBe("initial");
  });

  it("reloading gives the same state (the server is the source of truth)", () => {
    expect(hydrate(team(), pool)).toEqual(hydrate(team(), pool));
  });

  it("removes players who left the pool from the draft only, visibly", () => {
    const smaller = new Map(pool);
    smaller.delete(31);
    const sync = hydrate(team({ unavailable_player_ids: [32] }), smaller);
    expect(sync.removedIds.sort()).toEqual([31, 32]);
    expect(sync.draft.saved).toEqual(fromDto(dto)); // the saved squad stays exactly as stored
    expect(sync.draft.working.starters.FWD).toEqual([30]);
    expect(sync.draft.working.bench.FWD).toBeNull();
    expect(isDirty(sync.draft)).toBe(true); // needs an explicit save
  });

  it("keeps saved players Sport5 no longer offers", () => {
    const marked = new Map(pool);
    marked.set(31, { ...player(31, "FWD"), selectable: false, selection_status: "not_in_roster" });
    const sync = hydrate(team({ unselectable_player_ids: [31] }), marked);
    expect(sync.removedIds).toEqual([]);
    expect(sync.draft.working).toEqual(fromDto(dto));
    expect(isDirty(sync.draft)).toBe(false);
  });
});

describe("saving and cancelling", () => {
  it("confirms only what the server returned", () => {
    const loaded = hydrate(null, pool);
    const working = edit(loaded.draft, fromDto(dto));
    const saved = confirmSave(working, team({ version: 1 }));
    expect(saved.version).toBe(1);
    expect(saved.draft.saved).toEqual(fromDto(dto));
    expect(isDirty(saved.draft)).toBe(false);
  });

  it("a failed save leaves the draft and the version untouched", async () => {
    const loaded = hydrate(team(), pool);
    const changed = edit(loaded.draft, setCaptainOk(loaded.draft.working, 31));
    await expect(teamApi.save({ squad: toDto(changed.working), expected_version: 3 }, respond(503))).rejects.toMatchObject({ kind: "unavailable" });
    expect(isDirty(changed)).toBe(true);
    expect(changed.saved).toEqual(loaded.draft.saved);
  });

  it("cancel returns to the last server-saved squad", () => {
    const loaded = hydrate(team(), pool);
    const changed = edit(loaded.draft, setCaptainOk(loaded.draft.working, 31));
    expect(revert(changed).working).toEqual(fromDto(dto));
    expect(revert(changed).saved).toEqual(fromDto(dto));
  });

  it("after a version conflict the newer server version is only taken on request", () => {
    const loaded = hydrate(team(), pool);
    const mine = edit(loaded.draft, setCaptainOk(loaded.draft.working, 31));
    const newer = team({ version: 4, squad: { ...dto, captain_id: 20, vice_captain_id: 30 } });
    const taken = takeServerVersion(mine, newer, pool);
    expect(taken.version).toBe(4);
    expect(taken.draft.working.captainId).toBe(20);
    expect(isDirty(taken.draft)).toBe(false);
  });

  it("keeps existing draft interactions working on a loaded squad", () => {
    const loaded = hydrate(team(), pool);
    const bench = { ...loaded.draft.working, bench: { ...loaded.draft.working.bench, MID: null } };
    const result = addPlayer(bench, { kind: "bench", position: "MID" }, pool.get(40)!, pool, DEFAULT_RULES);
    expect(result.ok).toBe(true);
  });
});

function setCaptainOk(squad: ReturnType<typeof fromDto>, id: number) {
  const r = setCaptain(squad, id, "captain");
  if (!r.ok) throw new Error(r.error);
  return r.squad;
}

describe("guest drafts", () => {
  it("are kept in this tab and offered after sign-in as unsaved changes", () => {
    const storage = new MemoryStorage();
    storeGuestDraft(storage, fromDto(dto));
    expect(readGuestDraft(storage)).toEqual(fromDto(dto));
    const adopted = adoptGuestDraft(hydrate(team(), pool), readGuestDraft(storage));
    expect(adopted.adopted).toBe(true);
    expect(adopted.version).toBe(3); // the server version is kept: saving it is a normal, checked update
    clearGuestDraft(storage);
    expect(readGuestDraft(storage)).toBeNull();
  });

  it("an empty draft is not kept, and corrupt data is ignored", () => {
    const storage = new MemoryStorage();
    storeGuestDraft(storage, EMPTY_SQUAD);
    expect(storage.data.has(GUEST_DRAFT_KEY)).toBe(false);
    for (const bad of ["{", "null", JSON.stringify({ starters: { GK: ["x"] } }), JSON.stringify({ ...fromDto(dto), captainId: "30" })]) {
      storage.setItem(GUEST_DRAFT_KEY, bad);
      expect(readGuestDraft(storage)).toBeNull();
    }
    expect(adoptGuestDraft(hydrate(null, pool), null).adopted).toBe(false);
  });

  it("survives a storage that throws", () => {
    const broken = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("full"); }, removeItem: () => { throw new Error("denied"); } };
    expect(() => storeGuestDraft(broken, fromDto(dto))).not.toThrow();
    expect(readGuestDraft(broken)).toBeNull();
    expect(() => clearGuestDraft(broken)).not.toThrow();
    expect(readGuestDraft(null)).toBeNull();
  });
});

describe("team API", () => {
  it("loads the signed-in user's team without sending any owner id", async () => {
    const fetchImpl = respond(200, { season_id: 12, team: team(), window: {} });
    const res = await teamApi.load(undefined, fetchImpl);
    expect(res.team?.version).toBe(3);
    expect(fetchImpl).toHaveBeenCalledWith("/api/me/team", expect.objectContaining({ credentials: "same-origin", cache: "no-store" }));
  });

  it("saves with the expected version and only ids", async () => {
    const fetchImpl = respond(200, { season_id: 12, team: team({ version: 4 }), window: {} });
    await teamApi.save({ squad: dto, expected_version: 3 }, fetchImpl);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/me/team");
    expect(init.method).toBe("PUT");
    const body = JSON.parse(String(init.body));
    expect(body).toEqual({ squad: dto, expected_version: 3 });
    expect(JSON.stringify(body)).not.toMatch(/price|user|email|team_id/);
  });

  it("sends the initial name with the first squad but uses a name-only request for an existing team", async () => {
    const fetchImpl = respond(200, { season_id: 12, name: "אלופות אירופה" });
    await teamApi.save({ squad: dto, expected_version: null, name: "אלופות אירופה" }, fetchImpl);
    const initial = fetchImpl.mock.calls[0];
    expect(JSON.parse(String(initial[1]?.body))).toEqual({ squad: dto, expected_version: null, name: "אלופות אירופה" });
    await teamApi.setName("אלופות אירופה", fetchImpl);
    const naming = fetchImpl.mock.calls[1];
    expect(naming[0]).toBe("/api/me/team/name");
    expect(naming[1]).toMatchObject({ method: "PUT", credentials: "same-origin", cache: "no-store" });
    expect(JSON.parse(String(naming[1]?.body))).toEqual({ name: "אלופות אירופה" });
    await expect(teamApi.setName("שינוי", respond(409, {
      detail: { code: "team_name_locked", message: "שם הקבוצה כבר נשמר ולא ניתן לשנות אותו." },
    }))).rejects.toMatchObject({ kind: "conflict", details: { code: "team_name_locked" } });
  });

  it("maps every failure to a kind and a Hebrew message", async () => {
    const cases: [number, unknown, string][] = [
      [401, { detail: "not_authenticated" }, "unauthenticated"],
      [403, { detail: "cross_origin_request" }, "forbidden"],
      [409, { detail: { code: "version_conflict", message: "הקבוצה עודכנה", current: team({ version: 5 }) } }, "conflict"],
      [422, { detail: { code: "invalid_squad", message: "שחקן מופיע פעמיים", issues: [{ code: "duplicate_player", message: "שחקן מופיע פעמיים" }] } }, "invalid"],
      [422, { detail: [{ loc: ["body", "squad"], msg: "Field required" }] }, "invalid"],
      [423, { detail: { code: "squad_locked", message: "מחזור 6 בעיצומו", window: { state: "locked" } } }, "locked"],
      [503, { detail: "Database unavailable" }, "unavailable"],
      [500, undefined, "server"],
    ];
    for (const [status, body, kind] of cases) {
      const err = await teamApi.save({ squad: dto, expected_version: 1 }, respond(status, body)).catch((e: unknown) => e);
      expect(err).toBeInstanceOf(TeamApiError);
      expect((err as TeamApiError).kind).toBe(kind);
      expect((err as TeamApiError).message).toMatch(/[א-ת]/); // never raw English framework text
    }
    const conflict = (await teamApi.save({ squad: dto, expected_version: 1 }, respond(409, cases[2][1])).catch((e: unknown) => e)) as TeamApiError;
    expect(conflict.details.current?.version).toBe(5);
    const invalid = (await teamApi.save({ squad: dto, expected_version: 1 }, respond(422, cases[3][1])).catch((e: unknown) => e)) as TeamApiError;
    expect(invalid.details.issues?.[0].code).toBe("duplicate_player");
  });

  it("loads the signed-in user's results and matchday states without sending any owner id; guests get 401", async () => {
    const matchdays = [{ round_id: 290, round_index: 6, state: "awaiting_score", entered: true, entry_round_id: 289, locks_at: null, completed_at: null }];
    const fetchImpl = respond(200, { season_id: 12, results: [], matchdays });
    const res = await teamApi.results(undefined, fetchImpl);
    expect(res.matchdays?.[0].state).toBe("awaiting_score");
    expect(fetchImpl).toHaveBeenCalledWith("/api/me/results", expect.objectContaining({ credentials: "same-origin", cache: "no-store" }));
    const guest = (await teamApi.results(undefined, respond(401, { detail: "not_authenticated" })).catch((e: unknown) => e)) as TeamApiError;
    expect(guest.kind).toBe("unauthenticated");
  });

  it("reports a network failure without losing anything", async () => {
    const err = (await teamApi.load(undefined, vi.fn(async () => { throw new TypeError("offline"); })).catch((e: unknown) => e)) as TeamApiError;
    expect(err.kind).toBe("network");
    expect(initialDraft().baseline).toBeNull();
  });
});
