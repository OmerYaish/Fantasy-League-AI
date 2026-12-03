// Persisting the squad on the server (PUT /api/me/team) while keeping the draft model of draft.ts:
//   baseline - the user's last LOCKED squad, as the server reports it (an immutable matchday snapshot);
//              null in initial squad creation (no matchday has locked a squad of this user yet). Saving
//              never moves it: only the server's next matchday lock does;
//   saved    - the last squad the SERVER confirmed (or empty when there is none);
//   working  - the draft being edited.
// The server version travels with the saved squad so a stale tab can never overwrite a newer save. The
// server counts transfers itself on every save; the page's count is a preview of the same rule.

import type { SavedTeamDto, SquadDto, TransfersDto } from "./api";
import { cancelDraft, type DraftState } from "./draft";
import { EMPTY_SQUAD, type Squad } from "./lineup";
import { removePlayer, squadPlayerIds } from "./squad";
import { POSITIONS, type Player, type Position } from "./types";

export function toDto(squad: Squad): SquadDto {
  return {
    starters: { GK: [...squad.starters.GK], DEF: [...squad.starters.DEF], MID: [...squad.starters.MID], FWD: [...squad.starters.FWD] },
    bench: { ...squad.bench },
    captain_id: squad.captainId,
    vice_captain_id: squad.viceCaptainId,
  };
}

export function fromDto(dto: SquadDto): Squad {
  return {
    starters: { GK: [...dto.starters.GK], DEF: [...dto.starters.DEF], MID: [...dto.starters.MID], FWD: [...dto.starters.FWD] },
    bench: { GK: dto.bench.GK, DEF: dto.bench.DEF, MID: dto.bench.MID, FWD: dto.bench.FWD },
    captainId: dto.captain_id,
    viceCaptainId: dto.vice_captain_id,
  };
}

export interface ServerSync {
  draft: DraftState;
  version: number | null; // null: no team saved for this season yet
  removedIds: number[]; // saved players no longer in the pool, taken out of the working draft only
}

/**
 * State after loading the user's saved team. The saved squad is kept exactly as stored (changed prices
 * never reject it); players who left the pool are removed from the working draft only, so the change is
 * visible and needs an explicit save.
 */
export function hydrate(team: SavedTeamDto | null, players: Map<number, Player>, transfers: TransfersDto | null = null): ServerSync {
  const baseline = baselineOf(transfers);
  if (team === null) return { draft: { baseline, saved: EMPTY_SQUAD, working: EMPTY_SQUAD }, version: null, removedIds: [] };
  const saved = fromDto(team.squad);
  const gone = new Set(team.unavailable_player_ids);
  const removedIds = squadPlayerIds(saved).filter((id) => gone.has(id) || !players.has(id));
  const working = removedIds.reduce((squad, id) => removePlayer(squad, id), saved);
  return { draft: { baseline, saved, working }, version: team.version, removedIds };
}

/** The server's transfer baseline as a squad: null in initial creation or when the server sent none. */
export function baselineOf(transfers: TransfersDto | null | undefined): Squad | null {
  return transfers && transfers.mode !== "initial" && transfers.baseline ? fromDto(transfers.baseline.squad) : null;
}

/** After the server confirmed a save: its canonical squad becomes both saved and working. The baseline is
 * the server's (unchanged by saving; it only moves when a matchday locks). */
export function confirmSave(draft: DraftState, team: SavedTeamDto, transfers?: TransfersDto): ServerSync {
  const squad = fromDto(team.squad);
  const baseline = transfers ? baselineOf(transfers) : draft.baseline;
  return { draft: { ...draft, baseline, saved: squad, working: squad }, version: team.version, removedIds: [] };
}

/** The user chose to discard local changes and take the newer server version after a conflict. */
export function takeServerVersion(draft: DraftState, current: SavedTeamDto | null, players: Map<number, Player>): ServerSync {
  const next = hydrate(current, players);
  return { ...next, draft: { ...next.draft, baseline: draft.baseline } };
}

/** Cancel: back to the last server-confirmed squad. */
export function revert(draft: DraftState): DraftState {
  return cancelDraft(draft);
}

// --- guest drafts ------------------------------------------------------------------------------------
// A guest's squad lives in this browser tab (sessionStorage) so signing in, which leaves the page for
// Google, does not lose it. It is only ever a draft: after sign-in it is offered as unsaved changes.

export const GUEST_DRAFT_KEY = "fl_guest_draft_v1";

type Storage = Pick<globalThis.Storage, "getItem" | "setItem" | "removeItem">;

const isId = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v > 0;

function parseSquad(value: unknown): Squad | null {
  if (typeof value !== "object" || value === null) return null;
  const v = value as Record<string, unknown>;
  const starters = v.starters as Record<string, unknown> | undefined;
  const bench = v.bench as Record<string, unknown> | undefined;
  if (!starters || !bench) return null;
  const lines = {} as Record<Position, number[]>;
  const slots = {} as Record<Position, number | null>;
  for (const p of POSITIONS) {
    const line = starters[p];
    if (!Array.isArray(line) || line.length > 11 || !line.every(isId)) return null;
    lines[p] = [...line];
    const slot = bench[p];
    if (slot !== null && !isId(slot)) return null;
    slots[p] = slot;
  }
  const captainId = v.captainId === null || isId(v.captainId) ? v.captainId : undefined;
  const viceCaptainId = v.viceCaptainId === null || isId(v.viceCaptainId) ? v.viceCaptainId : undefined;
  if (captainId === undefined || viceCaptainId === undefined) return null;
  return { starters: lines, bench: slots, captainId, viceCaptainId };
}

export function storeGuestDraft(storage: Storage | null, squad: Squad): void {
  if (!storage) return;
  try {
    if (squadPlayerIds(squad).length === 0) storage.removeItem(GUEST_DRAFT_KEY);
    else storage.setItem(GUEST_DRAFT_KEY, JSON.stringify(squad));
  } catch {
    // storage full or disabled: the draft simply stays in memory
  }
}

export function readGuestDraft(storage: Storage | null): Squad | null {
  if (!storage) return null;
  try {
    const raw = storage.getItem(GUEST_DRAFT_KEY);
    const squad = raw ? parseSquad(JSON.parse(raw)) : null;
    return squad && squadPlayerIds(squad).length > 0 ? squad : null;
  } catch {
    return null;
  }
}

export function clearGuestDraft(storage: Storage | null): void {
  try {
    storage?.removeItem(GUEST_DRAFT_KEY);
  } catch {
    // ignore
  }
}

/** After sign-in: a guest draft becomes unsaved changes on top of the server state (never saved silently). */
export function adoptGuestDraft(sync: ServerSync, guest: Squad | null): ServerSync & { adopted: boolean } {
  if (guest === null) return { ...sync, adopted: false };
  return { ...sync, draft: { ...sync.draft, working: guest }, adopted: true };
}

export function browserSessionStorage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
}
