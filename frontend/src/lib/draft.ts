// Client-side squad drafts and transfer accounting. Nothing here reaches the server: "saved" means
// saved in this page's memory only.
//
// Three states are kept apart:
//   baseline - the squad finalized for the previous matchday; immutable until a new matchday is
//              finalized. null before any matchday was finalized (initial team creation).
//   saved    - the last locally saved draft.
//   working  - the draft being edited.
// Transfers are the players in `working` that are not in `baseline` (a set difference of player
// ids), so re-adding a baseline player, intermediate saves and starter/bench moves never count.

import { EMPTY_SQUAD, type Squad, type SquadRules } from "./lineup";
import { squadPlayerIds, validateSquad } from "./squad";
import type { Player } from "./types";

export interface DraftState {
  baseline: Squad | null;
  saved: Squad;
  working: Squad;
}

export function initialDraft(baseline: Squad | null = null): DraftState {
  const start = baseline ?? EMPTY_SQUAD;
  return { baseline, saved: start, working: start };
}

export interface TransferSummary {
  mode: "initial" | "transfers";
  playersIn: number[];
  playersOut: number[];
  count: number; // transfers made: players brought in against the baseline
  allowed: number | null; // per-matchday allowance from the season rules, if provided
  exceeded: boolean;
}

export function transferSummary(state: DraftState, rules: SquadRules): TransferSummary {
  if (state.baseline === null) {
    return { mode: "initial", playersIn: [], playersOut: [], count: 0, allowed: rules.transfersPerMatchday, exceeded: false };
  }
  const before = new Set(squadPlayerIds(state.baseline));
  const after = new Set(squadPlayerIds(state.working));
  const playersIn = [...after].filter((id) => !before.has(id));
  const playersOut = [...before].filter((id) => !after.has(id));
  const count = playersIn.length;
  const allowed = rules.transfersPerMatchday;
  return { mode: "transfers", playersIn, playersOut, count, allowed, exceeded: allowed !== null && count > allowed };
}

function sameSquad(a: Squad, b: Squad): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

export function isDirty(state: DraftState): boolean {
  return !sameSquad(state.working, state.saved);
}

export function edit(state: DraftState, working: Squad): DraftState {
  return { ...state, working };
}

/** Problems that block saving, combining squad rules with the transfer allowance. */
export function saveBlockers(state: DraftState, players: Map<number, Player>, rules: SquadRules): string[] {
  const issues = [...validateSquad(state.working, players, rules).issues];
  const transfers = transferSummary(state, rules);
  if (transfers.exceeded) issues.push(`בוצעו ${transfers.count} העברות, יותר מ־${transfers.allowed} המותרות למחזור.`);
  return issues;
}

export type SaveResult = { ok: true; state: DraftState } | { ok: false; issues: string[] };

/** Saves the working draft locally (this page only). The baseline does not change. */
export function saveDraft(state: DraftState, players: Map<number, Player>, rules: SquadRules): SaveResult {
  const issues = saveBlockers(state, players, rules);
  if (issues.length) return { ok: false, issues };
  return { ok: true, state: { ...state, saved: state.working } };
}

/** Discards unsaved changes, back to the last local save. */
export function cancelDraft(state: DraftState): DraftState {
  return { ...state, working: state.saved };
}

/**
 * Makes the saved squad the new baseline. Only a finalized matchday may do this; that will be the
 * server's decision (Step 12C), so the UI never calls it on its own.
 */
export function finalizeMatchday(state: DraftState): DraftState {
  return { baseline: state.saved, saved: state.saved, working: state.saved };
}
