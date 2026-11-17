import { describe, expect, it } from "vitest";

import { cancelDraft, edit, finalizeMatchday, initialDraft, isDirty, saveDraft, transferSummary, type DraftState } from "./draft";
import { EMPTY_SQUAD, LINE_LIMITS, type Squad, type SquadRules } from "./lineup";
import { addPlayer, moveToBench, removePlayer, setCaptain } from "./squad";
import type { Player, Position } from "./types";

const RULES: SquadRules = { starters: 11, lines: LINE_LIMITS, budget: 200_000_000, maxPerClub: 2, transfersPerMatchday: 3 };

let nextId = 1;
const player = (position: Position): Player => {
  const id = nextId++;
  return { id, team_id: id, name: `שחקן ${id}`, position, price: 5_000_000, shirt_number: null, image_url: null, official_points: null, official_stats: null, last_round: null };
};

function build() {
  const starters = [player("GK"), ...[1, 2, 3, 4].map(() => player("DEF")), ...[1, 2, 3, 4].map(() => player("MID")), player("FWD"), player("FWD")];
  const bench = { GK: player("GK"), DEF: player("DEF"), MID: player("MID"), FWD: player("FWD") };
  const spares = [player("DEF"), player("MID"), player("FWD"), player("FWD"), player("MID")];
  const players = new Map([...starters, ...Object.values(bench), ...spares].map((p) => [p.id, p]));
  const must = (r: ReturnType<typeof addPlayer>): Squad => {
    if (!r.ok) throw new Error(r.error);
    return r.squad;
  };
  let squad = EMPTY_SQUAD;
  for (const p of starters) squad = must(addPlayer(squad, { kind: "starter", position: p.position! }, p, players, RULES));
  for (const [pos, p] of Object.entries(bench)) squad = must(addPlayer(squad, { kind: "bench", position: pos as Position }, p, players, RULES));
  squad = must(setCaptain(squad, starters[5].id, "captain"));
  squad = must(setCaptain(squad, starters[9].id, "vice"));
  return { squad, players, starters, spares, must };
}

function saved(state: DraftState, players: Map<number, Player>): DraftState {
  const result = saveDraft(state, players, RULES);
  if (!result.ok) throw new Error(result.issues.join(" | "));
  return result.state;
}

describe("initial team creation", () => {
  it("counts no transfers before any baseline exists", () => {
    const { squad, players } = build();
    const state = edit(initialDraft(), squad);
    expect(transferSummary(state, RULES)).toMatchObject({ mode: "initial", count: 0, exceeded: false });
    expect(saveDraft(state, players, RULES).ok).toBe(true);
  });
});

describe("transfers against the baseline", () => {
  it("counts the difference of player-id sets, not clicks", () => {
    const { squad, players, starters, spares, must } = build();
    const state = finalizeMatchday(saved(edit(initialDraft(), squad), players));

    // Remove a defender, add another, remove that one again, add a third defender: one transfer.
    let working = removePlayer(state.working, starters[1].id);
    working = must(addPlayer(working, { kind: "starter", position: "DEF" }, spares[0], players, RULES));
    const summary = transferSummary(edit(state, working), RULES);
    expect(summary).toMatchObject({ mode: "transfers", count: 1, playersIn: [spares[0].id], playersOut: [starters[1].id] });
  });

  it("does not count removing and restoring a baseline player, even after intermediate saves", () => {
    const { squad, players, starters, spares, must } = build();
    let state = finalizeMatchday(saved(edit(initialDraft(), squad), players));
    const baselineDefender = starters[1];

    // Swap the defender out, save the draft, then bring the original back and save again.
    let working = removePlayer(state.working, baselineDefender.id);
    working = must(addPlayer(working, { kind: "starter", position: "DEF" }, spares[0], players, RULES));
    state = saved(edit(state, working), players);
    expect(transferSummary(state, RULES).count).toBe(1);

    working = removePlayer(state.working, spares[0].id);
    working = must(addPlayer(working, { kind: "starter", position: "DEF" }, baselineDefender, players, RULES));
    state = saved(edit(state, working), players);
    expect(transferSummary(state, RULES).count).toBe(0);
  });

  it("does not count starter/bench movement", () => {
    const { squad, players, starters, must } = build();
    const state = finalizeMatchday(saved(edit(initialDraft(), squad), players));
    const working = must(moveToBench(state.working, starters[1].id, players));
    expect(transferSummary(edit(state, working), RULES).count).toBe(0);
  });

  it("blocks saving beyond the per-matchday allowance", () => {
    const { squad, players, starters, spares, must } = build();
    const state = finalizeMatchday(saved(edit(initialDraft(), squad), players));
    // Four transfers: DEF, MID and two FWD (the vice-captain is replaced by re-selecting a starter).
    let w = state.working;
    const swaps: [Player, Player][] = [[starters[1], spares[0]], [starters[6], spares[1]], [starters[9], spares[2]], [starters[10], spares[3]]];
    for (const [out, inn] of swaps) {
      w = removePlayer(w, out.id);
      w = must(addPlayer(w, { kind: "starter", position: inn.position! }, inn, players, RULES));
    }
    w = must(setCaptain(w, spares[2].id, "vice"));
    const result = saveDraft(edit(state, w), players, RULES);
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.issues).toContain("בוצעו 4 העברות, יותר מ־3 המותרות למחזור.");
  });

  it("keeps the baseline unchanged by saves; only finalizing a matchday replaces it", () => {
    const { squad, players, starters, spares, must } = build();
    const state = finalizeMatchday(saved(edit(initialDraft(), squad), players));
    let w = removePlayer(state.working, starters[1].id);
    w = must(addPlayer(w, { kind: "starter", position: "DEF" }, spares[0], players, RULES));
    const afterSave = saved(edit(state, w), players);
    expect(afterSave.baseline).toBe(state.baseline);
    const next = finalizeMatchday(afterSave);
    expect(transferSummary(next, RULES).count).toBe(0);
  });
});

describe("save and cancel", () => {
  it("saves only a valid squad and reports why not", () => {
    const { players } = build();
    const result = saveDraft(initialDraft(), players, RULES);
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.issues[0]).toBe("חסרים 11 שחקנים בהרכב הפותח.");
  });

  it("cancels back to the last save and allows editing after saving", () => {
    const { squad, players, starters } = build();
    let state = saved(edit(initialDraft(), squad), players);
    expect(isDirty(state)).toBe(false);
    state = edit(state, removePlayer(state.working, starters[2].id));
    expect(isDirty(state)).toBe(true);
    state = cancelDraft(state);
    expect(isDirty(state)).toBe(false);
    expect(state.working).toEqual(squad);
  });
});
