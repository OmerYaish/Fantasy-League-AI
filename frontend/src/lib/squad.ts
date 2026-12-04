// Squad editing operations and validation. Pure functions: each operation returns a new squad or a
// Hebrew error explaining why the change is not allowed. Incomplete squads are allowed while
// editing; completeness is only required to save (see validateSquad).

import { formationLabel, type SlotTarget, type Squad, type SquadRules, starterCount } from "./lineup";
import { POSITION_LABEL } from "./format";
import { POSITIONS, type Player, type Position } from "./types";

export type EditResult = { ok: true; squad: Squad } | { ok: false, error: string };

const fail = (error: string): EditResult => ({ ok: false, error });

function clone(squad: Squad): Squad {
  return {
    starters: { GK: [...squad.starters.GK], DEF: [...squad.starters.DEF], MID: [...squad.starters.MID], FWD: [...squad.starters.FWD] },
    bench: { ...squad.bench },
    captainId: squad.captainId,
    viceCaptainId: squad.viceCaptainId,
  };
}

export function squadPlayerIds(squad: Squad): number[] {
  return [...POSITIONS.flatMap((p) => squad.starters[p]), ...POSITIONS.map((p) => squad.bench[p]).filter((id): id is number => id !== null)];
}

export function isStarter(squad: Squad, id: number): boolean {
  return POSITIONS.some((p) => squad.starters[p].includes(id));
}

export function benchPositionOf(squad: Squad, id: number): Position | null {
  return POSITIONS.find((p) => squad.bench[p] === id) ?? null;
}

export function squadCost(squad: Squad, players: Map<number, Player>): number {
  return squadPlayerIds(squad).reduce((sum, id) => sum + (players.get(id)?.price ?? 0), 0);
}

/** Starters per line after a change: can the line limits still all be met with the starters left? */
function lineupStillCompletable(counts: Record<Position, number>, rules: SquadRules): boolean {
  const total = POSITIONS.reduce((n, p) => n + counts[p], 0);
  if (total > rules.starters) return false;
  if (POSITIONS.some((p) => counts[p] > rules.lines[p].max)) return false;
  const stillRequired = POSITIONS.reduce((n, p) => n + Math.max(0, rules.lines[p].min - counts[p]), 0);
  return stillRequired <= rules.starters - total;
}

function starterCounts(squad: Squad): Record<Position, number> {
  return { GK: squad.starters.GK.length, DEF: squad.starters.DEF.length, MID: squad.starters.MID.length, FWD: squad.starters.FWD.length };
}

function lineupError(squad: Squad, position: Position, rules: SquadRules): string | null {
  const counts = starterCounts(squad);
  if (starterCount(squad) >= rules.starters) return `ההרכב הפותח כבר מלא (${rules.starters} שחקנים).`;
  if (counts[position] >= rules.lines[position].max) {
    return `אי אפשר להציב יותר מ־${rules.lines[position].max} שחקנים בעמדת ${POSITION_LABEL[position]} בהרכב הפותח.`;
  }
  counts[position] += 1;
  if (!lineupStillCompletable(counts, rules)) {
    const missing = POSITIONS.filter((p) => counts[p] < rules.lines[p].min)
      .map((p) => `${rules.lines[p].min - counts[p]} ${POSITION_LABEL[p]}`)
      .join(", ");
    return `הוספת ${POSITION_LABEL[position]} תמנע הרכב חוקי: עדיין חסרים ${missing}.`;
  }
  return null;
}

/** Budget, club limit and duplicate checks shared by every addition. */
/** Only players verified for UEFA's official List A/B may be added (unknown eligibility: the server decides). */
export function isSelectable(player: Player): boolean {
  return player.selectable !== false;
}

function additionError(squad: Squad, player: Player, players: Map<number, Player>, rules: SquadRules): string | null {
  if (squadPlayerIds(squad).includes(player.id)) return "השחקן כבר נמצא בקבוצה.";
  if (!isSelectable(player)) return "השחקן אינו רשום בסגל הרשמי של ליגת האלופות, ולכן אינו זמין לבחירה.";
  if (!player.position) return "לשחקן אין עמדה ידועה, ולכן אי אפשר להוסיף אותו.";
  if (player.price === null) return "לשחקן אין מחיר ידוע, ולכן אי אפשר להוסיף אותו.";
  if (rules.budget !== null) {
    const remaining = rules.budget - squadCost(squad, players);
    if (player.price > remaining) {
      return `אין מספיק תקציב: מחיר השחקן ${(player.price / 1e6).toFixed(1)} מ׳ והתקציב הפנוי ${(remaining / 1e6).toFixed(1)} מ׳.`;
    }
  }
  if (rules.maxPerClub !== null) {
    const sameClub = squadPlayerIds(squad).filter((id) => players.get(id)?.team_id === player.team_id).length;
    if (sameClub >= rules.maxPerClub) return `אפשר לבחור לכל היותר ${rules.maxPerClub} שחקנים מאותה קבוצה.`;
  }
  return null;
}

/**
 * Adds a player where the clicked "+" points. A pitch "+" accepts any position that keeps a valid
 * lineup reachable (the clicked line is only a hint); a bench "+" accepts only its slot's position.
 */
export function addPlayer(squad: Squad, target: SlotTarget, player: Player, players: Map<number, Player>, rules: SquadRules): EditResult {
  const error = additionError(squad, player, players, rules);
  if (error) return fail(error);
  const position = player.position!;
  const next = clone(squad);
  if (target.kind === "bench") {
    if (position !== target.position) return fail(`מקום זה בספסל מיועד ל${POSITION_LABEL[target.position]} בלבד.`);
    if (squad.bench[position] !== null) return fail(`מקום ה${POSITION_LABEL[position]} בספסל כבר תפוס.`);
    next.bench[position] = player.id;
    return { ok: true, squad: next };
  }
  const lineError = lineupError(squad, position, rules);
  if (lineError) return fail(lineError);
  next.starters[position].push(player.id);
  return { ok: true, squad: next };
}

/** Removes a player from the draft; a removed captain or vice-captain leaves that role empty. */
export function removePlayer(squad: Squad, id: number): Squad {
  const next = clone(squad);
  for (const p of POSITIONS) {
    next.starters[p] = next.starters[p].filter((x) => x !== id);
    if (next.bench[p] === id) next.bench[p] = null;
  }
  if (next.captainId === id) next.captainId = null;
  if (next.viceCaptainId === id) next.viceCaptainId = null;
  return next;
}

/** Starter to bench. If the bench slot of that position is taken, the two players swap places. */
export function moveToBench(squad: Squad, id: number, players: Map<number, Player>): EditResult {
  const position = players.get(id)?.position;
  if (!position || !squad.starters[position].includes(id)) return fail("השחקן אינו בהרכב הפותח.");
  const next = clone(squad);
  const benched = next.bench[position];
  next.starters[position] = next.starters[position].filter((x) => x !== id);
  if (benched !== null) next.starters[position].push(benched);
  next.bench[position] = id;
  if (next.captainId === id) next.captainId = null;
  if (next.viceCaptainId === id) next.viceCaptainId = null;
  return { ok: true, squad: next };
}

/** Bench to starters, when the lineup has room for that position. */
export function moveToStarters(squad: Squad, id: number, players: Map<number, Player>, rules: SquadRules): EditResult {
  const position = benchPositionOf(squad, id);
  if (!position || players.get(id)?.position !== position) return fail("השחקן אינו בספסל.");
  const lineError = lineupError(squad, position, rules);
  if (lineError) return fail(`${lineError} אפשר להחליף אותו עם שחקן בהרכב באותה עמדה.`);
  const next = clone(squad);
  next.bench[position] = null;
  next.starters[position].push(id);
  return { ok: true, squad: next };
}

/** Swaps a bench player with a starter of the same position (the formation is unchanged). */
export function swapWithStarter(squad: Squad, benchId: number, starterId: number): EditResult {
  const position = benchPositionOf(squad, benchId);
  if (!position) return fail("השחקן אינו בספסל.");
  if (!squad.starters[position].includes(starterId)) return fail(`אפשר להחליף רק עם ${POSITION_LABEL[position]} מההרכב הפותח.`);
  const next = clone(squad);
  next.starters[position] = next.starters[position].map((x) => (x === starterId ? benchId : x));
  next.bench[position] = starterId;
  if (next.captainId === starterId) next.captainId = null;
  if (next.viceCaptainId === starterId) next.viceCaptainId = null;
  return { ok: true, squad: next };
}

/** Captain and vice-captain must be two different starters. Choosing the current vice as captain empties the vice role. */
export function setCaptain(squad: Squad, id: number, role: "captain" | "vice"): EditResult {
  if (!isStarter(squad, id)) return fail("רק שחקן מההרכב הפותח יכול להיות קפטן או סגן קפטן.");
  const next = clone(squad);
  if (role === "captain") {
    next.captainId = id;
    if (next.viceCaptainId === id) next.viceCaptainId = null;
  } else {
    next.viceCaptainId = id;
    if (next.captainId === id) next.captainId = null;
  }
  return { ok: true, squad: next };
}

export interface SquadValidation {
  complete: boolean; // ready to save
  issues: string[]; // Hebrew, empty when complete
  cost: number;
  remaining: number | null;
  formation: string | null;
}

/** Everything a squad needs before it can be saved. */
export function validateSquad(squad: Squad, players: Map<number, Player>, rules: SquadRules): SquadValidation {
  const issues: string[] = [];
  const ids = squadPlayerIds(squad);
  if (new Set(ids).size !== ids.length) issues.push("שחקן מופיע בקבוצה יותר מפעם אחת.");
  // Same checks as the server (backend/app/services/squad_rules.py): every player must be in the pool,
  // with a known position and price, and placed on his own line.
  if (ids.some((id) => !players.has(id))) issues.push("שחקן בקבוצה אינו זמין במאגר השחקנים של העונה.");
  if (ids.some((id) => players.has(id) && (players.get(id)!.position === null || players.get(id)!.price === null))) {
    issues.push("לשחקן בקבוצה חסרים נתוני עמדה או מחיר.");
  }
  for (const p of POSITIONS) {
    if (squad.starters[p].some((id) => { const pos = players.get(id)?.position; return pos !== undefined && pos !== null && pos !== p; })) {
      issues.push(`שחקן מוצב בשורת ה${POSITION_LABEL[p]} אך אינו משחק בעמדה זו.`);
    }
  }
  const missingStarters = rules.starters - starterCount(squad);
  if (missingStarters > 0) issues.push(`חסרים ${missingStarters} שחקנים בהרכב הפותח.`);
  for (const p of POSITIONS) {
    const n = squad.starters[p].length;
    const { min, max } = rules.lines[p];
    if (n > max) issues.push(`יותר מדי שחקנים בעמדת ${POSITION_LABEL[p]} (${n}, מקסימום ${max}).`);
    else if (missingStarters <= 0 && n < min) issues.push(`חסר ${POSITION_LABEL[p]} בהרכב הפותח (מינימום ${min}).`);
  }
  const emptyBench = POSITIONS.filter((p) => squad.bench[p] === null);
  if (emptyBench.length) issues.push(`חסרים מחליפים בספסל: ${emptyBench.map((p) => POSITION_LABEL[p]).join(", ")}.`);
  for (const p of POSITIONS) {
    const id = squad.bench[p];
    if (id !== null && players.get(id)?.position !== p) issues.push(`במקום ה${POSITION_LABEL[p]} בספסל יושב שחקן מעמדה אחרת.`);
  }
  if (squad.captainId === null || !isStarter(squad, squad.captainId)) issues.push("יש לבחור קפטן מההרכב הפותח.");
  if (squad.viceCaptainId === null || !isStarter(squad, squad.viceCaptainId)) issues.push("יש לבחור סגן קפטן מההרכב הפותח.");
  if (squad.captainId !== null && squad.captainId === squad.viceCaptainId) issues.push("הקפטן וסגן הקפטן חייבים להיות שחקנים שונים.");
  const cost = squadCost(squad, players);
  const remaining = rules.budget === null ? null : rules.budget - cost;
  if (remaining !== null && remaining < 0) issues.push(`חריגה מהתקציב ב־${(-remaining / 1e6).toFixed(1)} מ׳.`);
  if (rules.maxPerClub !== null) {
    const perClub = new Map<number, number>();
    for (const id of ids) {
      const team = players.get(id)?.team_id;
      if (team !== undefined) perClub.set(team, (perClub.get(team) ?? 0) + 1);
    }
    if ([...perClub.values()].some((n) => n > rules.maxPerClub!)) issues.push(`יותר מ־${rules.maxPerClub} שחקנים מאותה קבוצה.`);
  }
  return { complete: issues.length === 0, issues, cost, remaining, formation: formationLabel(squad, rules) };
}
