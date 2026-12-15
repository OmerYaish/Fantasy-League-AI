"use client";

import { useCallback, useId, useState, type ReactNode } from "react";

import { standingsRounds } from "@/lib/leagueStandings";
import { LeagueApiError, leaguesApi, type LeagueStandingsDto } from "@/lib/leaguesSource";

import LeagueRead from "./LeagueRead";
import MemberSquad from "./MemberSquad";
import StandingsTable, { type StandingMemberActions } from "./StandingsTable";

function RoundTable({ data, onExpired, onRevoked, memberActions }: {
  data: LeagueStandingsDto & { round_id: number }; onExpired: () => void; onRevoked: () => void;
  memberActions?: StandingMemberActions;
}) {
  const [memberId, setMemberId] = useState<string | null>(null);
  return (
    <>
      <StandingsTable entries={data.entries} roundId={data.round_id} onViewSquad={(entry) => setMemberId(entry.member_id)} memberActions={memberActions} />
      {memberId && <MemberSquad key={memberId} leagueId={data.league_id} memberId={memberId} seasonId={data.season_id}
        roundId={data.round_id} onClose={() => setMemberId(null)} onExpired={onExpired} onRevoked={onRevoked} />}
    </>
  );
}

function StandingsRead({ leagueId, seasonId, roundId, onExpired, onRevoked, children }: {
  leagueId: string; seasonId: number; roundId: number | null;
  onExpired: () => void; onRevoked: () => void; children: (data: LeagueStandingsDto) => ReactNode;
}) {
  const load = useCallback(async (signal: AbortSignal) => {
    const data = await leaguesApi.standings(leagueId, roundId, signal);
    if (!data || data.league_id !== leagueId || data.season_id !== seasonId || data.round_id !== roundId
      || !Array.isArray(data.entries) || !Array.isArray(data.available_rounds)) {
      throw new LeagueApiError("לא ניתן לאמת את טבלת הליגה שהתבקשה.", null);
    }
    return data;
  }, [leagueId, seasonId, roundId]);
  return <LeagueRead load={load} onExpired={onExpired} onRevoked={onRevoked}>{children}</LeagueRead>;
}

export default function LeagueStandings({ leagueId, seasonId, onExpired, onRevoked, memberActions }: {
  leagueId: string; seasonId: number; onExpired: () => void; onRevoked: () => void;
  memberActions?: StandingMemberActions;
}) {
  const [roundId, setRoundId] = useState<number | null>(null);
  const [refresh, setRefresh] = useState(0);
  const selectId = useId();
  return (
    <section aria-label="דירוג הליגה" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xl font-extrabold">טבלת הדירוג</h3>
        <button type="button" className="btn btn-ghost" onClick={() => setRefresh((n) => n + 1)}>רענון הטבלה</button>
      </div>
      <StandingsRead key={refresh} leagueId={leagueId} seasonId={seasonId} roundId={null} onExpired={onExpired} onRevoked={onRevoked}>
        {(overall) => {
          const rounds = standingsRounds(overall);
          const knownRound = roundId === null || rounds.some((round) => round.id === roundId);
          return (
            <div className="space-y-4">
              <div>
                <label htmlFor={selectId} className="mb-1 block text-sm font-bold">תצוגת הטבלה</label>
                <select id={selectId} className="field min-h-11" value={roundId ?? ""} onChange={(e) => setRoundId(e.target.value === "" ? null : Number(e.target.value))}>
                  <option value="">טבלה כללית</option>
                  {rounds.map((round) => <option key={round.id} value={round.id}>{round.label}</option>)}
                  {!knownRound && <option value={roundId ?? ""} disabled>פרטי המחזור אינם זמינים</option>}
                </select>
                {!rounds.length && <p className="mt-1 text-xs text-ink-300">אין כרגע מחזורים עם נעילה מאומתת להצגה.</p>}
              </div>
              {!overall.coverage_verified && <p className="notice notice-warn">לא ניתן לאמת את כיסוי הניקוד לעונה. סכומים חלקיים אינם מדורגים.</p>}
              {roundId === null ? <StandingsTable entries={overall.entries} roundId={null} memberActions={memberActions} /> : !knownRound ? (
                <p className="notice notice-warn">פרטי המחזור שנבחר אינם זמינים. בחרו תצוגה אחרת.</p>
              ) : (
                <StandingsRead key={roundId} leagueId={leagueId} seasonId={seasonId} roundId={roundId} onExpired={onExpired} onRevoked={onRevoked}>
                  {(data) => <RoundTable data={{ ...data, round_id: roundId }} onExpired={onExpired} onRevoked={onRevoked} memberActions={memberActions} />}
                </StandingsRead>
              )}
              <p className="text-xs text-ink-300">בחרו מחזור ולחצו על שם קבוצה כדי לצפות בהרכב שמור. רק הרכבים ממחזורים שננעלו זמינים לצפייה.</p>
              <p className="text-xs leading-relaxed text-ink-300">הנקודות והמיקומים מגיעים מתוצאות הקבוצות השמורות בשרת. נתון חסר אינו אפס. תוצאות קודמות של קבוצה זכאית נספרות גם בהצטרפות מאוחרת.</p>
            </div>
          );
        }}
      </StandingsRead>
    </section>
  );
}
