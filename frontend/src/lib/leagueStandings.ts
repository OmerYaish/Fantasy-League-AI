import type { LeagueStanding, LeagueStandingsDto, RoundScoreState } from "./leaguesSource";

const ROUND_NOTES: Record<RoundScoreState, string> = {
  scored: "נקודות שנקלטו",
  not_entered: "ללא קבוצה למחזור זה",
  upcoming: "המחזור טרם ננעל",
  in_progress: "המחזור פעיל",
  awaiting_score: "הניקוד טרם נקלט",
  incomplete: "חסרים נתונים למחזור",
  unavailable: "נתוני המחזור אינם זמינים",
};

/** Presentation only: scores, ordering, eligibility and ranks are exclusively server-owned. */
export function standingView(entry: LeagueStanding, roundId: number | null) {
  const rank = entry.rank === null ? "—" : `${entry.tied ? "=" : ""}${entry.rank}`;
  if (roundId !== null) {
    const round = entry.rounds.find((r) => r.round_id === roundId);
    return { rank, value: entry.points, partial: false, note: round ? ROUND_NOTES[round.state] : "נתוני המחזור אינם זמינים" };
  }
  if (entry.points !== null) return { rank, value: entry.points, partial: false, note: `${entry.coverage.counted_rounds} מחזורים עם ניקוד` };
  if (entry.known_total !== null) return {
    rank, value: entry.known_total, partial: true,
    note: entry.coverage.verified ? "סכום חלקי · ללא דירוג" : "סכום ידוע · כיסוי הניקוד טרם אומת, ללא דירוג",
  };
  return {
    rank, value: null, partial: false,
    note: entry.score_state === "unavailable" ? "נתוני הניקוד אינם זמינים"
      : entry.score_state === "pending" ? "ממתינים לקליטת נקודות"
      : entry.score_state === "partial" ? "חסרים נתונים · ללא דירוג" : "אין עדיין ניקוד להצגה",
  };
}

export function standingsRounds(standings: LeagueStandingsDto) {
  return [...new Map(standings.entries.flatMap((entry) => entry.rounds).map((round) => [round.round_id, {
    id: round.round_id, label: round.round_index === null ? `מחזור מזהה ${round.round_id}` : `מחזור ${round.round_index}`,
  }])).values()];
}
