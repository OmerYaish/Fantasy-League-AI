"use client";

import { useCallback, useEffect, useState } from "react";

import Bench from "@/components/myteam/Bench";
import Pitch from "@/components/myteam/Pitch";
import Modal from "@/components/ui/Modal";
import { formatPoints } from "@/lib/format";
import { DEFAULT_RULES, type Squad } from "@/lib/lineup";
import { LeagueApiError, leaguesApi, type LeagueSquadDto } from "@/lib/leaguesSource";

import LeagueRead from "./LeagueRead";

export function MemberSquadContent({ data }: { data: LeagueSquadDto }) {
  const squad: Squad = {
    starters: data.squad.starters, bench: data.squad.bench,
    captainId: data.squad.captain_id, viceCaptainId: data.squad.vice_captain_id,
  };
  const players = new Map(data.players.map((player) => [player.id, { ...player, name: player.name ?? `שחקן ${player.id}` }]));
  const clubs = new Map(data.clubs.map((club) => [club.id, club]));
  const points = new Map(data.result.players.map((line) => [line.player_id, line.official_points]));
  const pointsFor = (player: { id: number }) => points.get(player.id) ?? null;
  const name = (id: number) => players.get(id)?.name ?? `שחקן ${id}`;
  const round = data.round_index === null ? `מחזור מזהה ${data.round_id}` : `מחזור ${data.round_index}`;
  return (
    <article aria-label="הרכב שמור למחזור" className="space-y-4 pb-4">
      <header className="space-y-2 px-4">
        <p className="stamp">{round} · צפייה בלבד</p>
        <h3 className="break-words text-xl font-extrabold [overflow-wrap:anywhere]">{data.team_name ?? "קבוצה ללא שם"}</h3>
        <p className="break-words text-sm text-ink-300">{data.manager_name ?? "שם המנהל אינו זמין"}</p>
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span>מערך <b dir="ltr" className="num">{data.formation}</b></span>
          <span>נקודות הקבוצה: <b dir="ltr" className="num text-xl text-spark-hi">{formatPoints(data.result.total_points)}</b></span>
        </div>
        <p className="text-xs leading-relaxed text-ink-300">קפטן: {name(data.squad.captain_id)} · סגן קפטן: {name(data.squad.vice_captain_id)}</p>
        {data.carried_from_round_id !== null && <p className="text-xs text-ink-300">ההרכב הועבר מהרכב שמור זכאי קודם, בהתאם לכללי המחזור.</p>}
        {data.result.state !== "scored" && <p className="notice notice-warn">
          {data.result.state === "incomplete" ? "תוצאת הקבוצה אינה מלאה. מוצגות רק נקודות אישיות שנשמרו."
            : data.result.state === "unavailable" ? "לא ניתן לאמת את תוצאת הקבוצה למחזור זה."
            : "אין עדיין תוצאה שמורה למחזור זה."}
        </p>}
      </header>
      <div>
        <Pitch squad={squad} rules={DEFAULT_RULES} players={players} clubs={clubs} pointsFor={pointsFor} readOnly />
        <Bench squad={squad} players={players} clubs={clubs} pointsFor={pointsFor} readOnly />
      </div>
      <p className="px-4 text-xs leading-relaxed text-ink-300">הכרטיסים מציגים נקודות אישיות מהתוצאה השמורה, לפני השפעת קפטן וחילופים. סך הקבוצה מגיע ישירות מהתוצאה השמורה. מקף מציין נתון חסר, לא אפס.</p>
      {data.players.some((player) => !player.metadata_available) && <p className="px-4 text-xs text-ink-300">לשחקנים ללא פרטים מוצג המזהה השמור; הם לא הוסרו מההרכב.</p>}
    </article>
  );
}

export default function MemberSquad({ leagueId, memberId, seasonId, roundId, onClose, onExpired, onRevoked }: {
  leagueId: string; memberId: string; seasonId: number; roundId: number;
  onClose: () => void; onExpired: () => void; onRevoked: () => void;
}) {
  const [attempt, setAttempt] = useState(0);
  const load = useCallback(async (signal: AbortSignal) => {
    const data = await leaguesApi.squad(leagueId, memberId, seasonId, roundId, signal);
    if (!data || data.league_id !== leagueId || data.member_id !== memberId || data.season_id !== seasonId
      || data.round_id !== roundId || !data.squad || !Array.isArray(data.players) || !Array.isArray(data.result?.players)) {
      throw new LeagueApiError("לא ניתן לאמת את ההרכב שהתבקש.", null);
    }
    return data;
  }, [leagueId, memberId, seasonId, roundId]);
  useEffect(() => {
    const refresh = () => { if (!document.hidden) setAttempt((n) => n + 1); };
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, []);
  return (
    <Modal label="הרכב משתתף למחזור" onClose={onClose}>
      <div className="flex flex-wrap items-center gap-2 px-4 pb-4 pe-16 pt-5">
        <h2 className="text-lg font-extrabold">הרכב המשתתף</h2>
        <button type="button" className="btn btn-ghost text-xs" onClick={() => setAttempt((n) => n + 1)}>בדיקה מחדש</button>
      </div>
      <LeagueRead key={attempt} load={load} onExpired={onExpired} onRevoked={onRevoked}>
        {(data) => <MemberSquadContent data={data} />}
      </LeagueRead>
    </Modal>
  );
}
