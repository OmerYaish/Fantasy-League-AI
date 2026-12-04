import { describe, expect, it } from "vitest";

import { EMPTY_SQUAD, formationLabel, pitchLines, type SlotTarget, type Squad, type SquadRules, LINE_LIMITS } from "./lineup";
import { addPlayer, moveToBench, moveToStarters, removePlayer, setCaptain, swapWithStarter, validateSquad, type EditResult } from "./squad";
import type { Player, Position } from "./types";

const RULES: SquadRules = { starters: 11, lines: LINE_LIMITS, budget: 120_000_000, maxPerClub: 2, transfersPerMatchday: 3 };

let nextId = 1;
function player(position: Position, price = 5_000_000, team = nextId): Player {
  const id = nextId++;
  return { id, team_id: team, name: `שחקן ${id}`, position, price, shirt_number: null, image_url: null, official_points: null, official_stats: null, last_round: null };
}

function pool(players: Player[]) {
  return new Map(players.map((p) => [p.id, p]));
}

function ok(result: EditResult): Squad {
  if (!result.ok) throw new Error(result.error);
  return result.squad;
}

const PITCH = (position: Position): SlotTarget => ({ kind: "starter", position });
const BENCH = (position: Position): SlotTarget => ({ kind: "bench", position });

/** A complete, valid 4-4-2 squad with captain and vice-captain, all from different clubs. */
function fullSquad() {
  const starters = [player("GK"), ...[1, 2, 3, 4].map(() => player("DEF")), ...[1, 2, 3, 4].map(() => player("MID")), player("FWD"), player("FWD")];
  const bench = { GK: player("GK"), DEF: player("DEF"), MID: player("MID"), FWD: player("FWD") };
  const players = pool([...starters, ...Object.values(bench)]);
  let squad = EMPTY_SQUAD;
  for (const p of starters) squad = ok(addPlayer(squad, PITCH(p.position!), p, players, RULES));
  for (const [pos, p] of Object.entries(bench)) squad = ok(addPlayer(squad, BENCH(pos as Position), p, players, RULES));
  squad = ok(setCaptain(squad, starters[5].id, "captain"));
  squad = ok(setCaptain(squad, starters[9].id, "vice"));
  return { squad, players, starters, bench };
}

describe("squad composition", () => {
  it("accepts a complete valid squad", () => {
    const { squad, players } = fullSquad();
    const v = validateSquad(squad, players, RULES);
    expect(v.issues).toEqual([]);
    expect(v.complete).toBe(true);
    expect(v.formation).toBe("4-4-2");
    expect(v.cost).toBe(75_000_000);
    expect(v.remaining).toBe(45_000_000);
  });

  it("allows incomplete squads while editing but reports what is missing", () => {
    const gk = player("GK");
    const squad = ok(addPlayer(EMPTY_SQUAD, PITCH("GK"), gk, pool([gk]), RULES));
    const v = validateSquad(squad, pool([gk]), RULES);
    expect(v.complete).toBe(false);
    expect(v.issues).toContain("חסרים 10 שחקנים בהרכב הפותח.");
    expect(v.issues.some((i) => i.startsWith("חסרים מחליפים בספסל"))).toBe(true);
  });

  it("never allows the same player twice", () => {
    const { squad, players, starters } = fullSquad();
    const removed = removePlayer(squad, starters[1].id);
    const result = addPlayer(removed, BENCH("DEF"), starters[2], players, RULES);
    expect(result).toEqual({ ok: false, error: "השחקן כבר נמצא בקבוצה." });
  });

  it("rejects a second goalkeeper and a sixth defender in the lineup", () => {
    const gk1 = player("GK"), gk2 = player("GK");
    const players = pool([gk1, gk2]);
    const squad = ok(addPlayer(EMPTY_SQUAD, PITCH("GK"), gk1, players, RULES));
    const result = addPlayer(squad, PITCH("GK"), gk2, players, RULES);
    expect(result.ok).toBe(false);

    const defs = [1, 2, 3, 4, 5, 6].map(() => player("DEF"));
    const dp = pool(defs);
    let s = EMPTY_SQUAD;
    for (const d of defs.slice(0, 5)) s = ok(addPlayer(s, PITCH("DEF"), d, dp, RULES));
    const sixth = addPlayer(s, PITCH("DEF"), defs[5], dp, RULES);
    expect(sixth.ok).toBe(false);
    if (!sixth.ok) expect(sixth.error).toContain("יותר מ־5");
  });

  it("rejects an addition that would make a valid lineup impossible", () => {
    // 1 GK + 5 DEF + 4 MID = 10: the last starter must be a forward.
    const players = [player("GK"), ...[1, 2, 3, 4, 5].map(() => player("DEF")), ...[1, 2, 3, 4].map(() => player("MID"))];
    const extraMid = player("MID");
    const forward = player("FWD");
    const all = pool([...players, extraMid, forward]);
    let squad = EMPTY_SQUAD;
    for (const p of players) squad = ok(addPlayer(squad, PITCH(p.position!), p, all, RULES));
    const result = addPlayer(squad, PITCH("MID"), extraMid, all, RULES);
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error).toContain("חלוץ");
    expect(addPlayer(squad, PITCH("MID"), forward, all, RULES).ok).toBe(true); // clicked line is only a hint
  });
});

describe("cross-position changes", () => {
  it("lets a removed defender's place be taken by a midfielder", () => {
    const { squad, players, starters } = fullSquad();
    const mid = player("MID");
    players.set(mid.id, mid);
    const removed = removePlayer(squad, starters[1].id); // a defender: 3-4-2, 10 starters
    const added = ok(addPlayer(removed, PITCH("DEF"), mid, players, RULES)); // clicked a DEF slot
    expect(formationLabel(added, RULES)).toBe("3-5-2");
    expect(validateSquad(added, players, RULES).complete).toBe(true);
  });

  it("shows empty slots that keep the rules satisfiable", () => {
    const lines = pitchLines(EMPTY_SQUAD, RULES).map((l) => [l.position, l.requiredEmpty, l.canAddMore]);
    expect(lines).toEqual([["GK", 1, false], ["DEF", 3, true], ["MID", 3, true], ["FWD", 1, true]]);
  });
});

describe("bench", () => {
  it("accepts only the slot's position and one player per slot", () => {
    const mid = player("MID"), mid2 = player("MID"), def = player("DEF");
    const players = pool([mid, mid2, def]);
    expect(addPlayer(EMPTY_SQUAD, BENCH("DEF"), mid, players, RULES)).toEqual({ ok: false, error: "מקום זה בספסל מיועד למגן בלבד." });
    const squad = ok(addPlayer(EMPTY_SQUAD, BENCH("MID"), mid, players, RULES));
    expect(addPlayer(squad, BENCH("MID"), mid2, players, RULES).ok).toBe(false);
  });

  it("moves a starter to the bench by swapping with the same-position substitute", () => {
    const { squad, players, starters, bench } = fullSquad();
    const moved = ok(moveToBench(squad, starters[1].id, players));
    expect(moved.bench.DEF).toBe(starters[1].id);
    expect(moved.starters.DEF).toContain(bench.DEF.id);
    expect(validateSquad(moved, players, RULES).complete).toBe(true); // not a structural change
  });

  it("moves a substitute up only when the lineup has room, otherwise suggests a swap", () => {
    const { squad, players, bench, starters } = fullSquad();
    const full = moveToStarters(squad, bench.MID.id, players, RULES);
    expect(full.ok).toBe(false);
    if (!full.ok) expect(full.error).toContain("אפשר להחליף");
    const swapped = ok(swapWithStarter(squad, bench.MID.id, starters[6].id));
    expect(swapped.starters.MID).toContain(bench.MID.id);
    expect(swapped.bench.MID).toBe(starters[6].id);
    expect(swapWithStarter(squad, bench.MID.id, starters[1].id).ok).toBe(false); // a defender

    const withRoom = removePlayer(squad, starters[6].id);
    const up = ok(moveToStarters(withRoom, bench.MID.id, players, RULES));
    expect(up.bench.MID).toBeNull();
    expect(up.starters.MID).toContain(bench.MID.id);
  });
});

describe("budget and club limits", () => {
  it("blocks an addition that exceeds the remaining budget", () => {
    const rich = player("FWD", 15_000_000);
    const rules = { ...RULES, budget: 10_000_000 };
    const result = addPlayer(EMPTY_SQUAD, PITCH("FWD"), rich, pool([rich]), rules);
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error).toContain("אין מספיק תקציב");
  });

  it("blocks a third player from the same club, on the pitch or the bench", () => {
    const a = player("DEF", 5e6, 99), b = player("MID", 5e6, 99), c = player("FWD", 5e6, 99);
    const players = pool([a, b, c]);
    let squad = ok(addPlayer(EMPTY_SQUAD, PITCH("DEF"), a, players, RULES));
    squad = ok(addPlayer(squad, BENCH("MID"), b, players, RULES));
    expect(addPlayer(squad, PITCH("FWD"), c, players, RULES)).toEqual({ ok: false, error: "אפשר לבחור לכל היותר 2 שחקנים מאותה קבוצה." });
  });

  it("uses no budget or club limit when the API does not provide one", () => {
    const rich = player("FWD", 500_000_000);
    expect(addPlayer(EMPTY_SQUAD, PITCH("FWD"), rich, pool([rich]), { ...RULES, budget: null, maxPerClub: null }).ok).toBe(true);
  });
});

describe("captain and vice-captain", () => {
  it("must be two different starters", () => {
    const { squad, bench, starters } = fullSquad();
    expect(setCaptain(squad, bench.FWD.id, "captain").ok).toBe(false);
    const same = ok(setCaptain(squad, starters[9].id, "captain")); // the current vice
    expect(same.captainId).toBe(starters[9].id);
    expect(same.viceCaptainId).toBeNull();
  });

  it("requires a replacement after the captain is removed or benched", () => {
    const { squad, players, starters } = fullSquad();
    const removed = removePlayer(squad, starters[5].id);
    expect(removed.captainId).toBeNull();
    expect(validateSquad(removed, players, RULES).issues).toContain("יש לבחור קפטן מההרכב הפותח.");

    const benched = ok(moveToBench(squad, starters[9].id, players)); // the vice, a forward
    expect(benched.viceCaptainId).toBeNull();
    expect(validateSquad(benched, players, RULES).issues).toContain("יש לבחור סגן קפטן מההרכב הפותח.");
  });
});

describe("Sport5 selectability", () => {
  it("never adds a player Sport5's team builder does not offer", () => {
    const hidden = { ...player("GK"), selectable: false, selection_status: "not_in_roster", uefa_registration_status: "verified_registered" };
    const res = addPlayer(EMPTY_SQUAD, PITCH("GK"), hidden, pool([hidden]), RULES);
    expect(res.ok).toBe(false);
    const offered = { ...player("GK"), selectable: true, selection_status: "selectable", uefa_registration_status: "not_verified" };
    expect(addPlayer(EMPTY_SQUAD, PITCH("GK"), offered, pool([offered]), RULES).ok).toBe(true);
  });
});
