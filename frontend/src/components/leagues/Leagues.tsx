"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { LeagueDataState, LeagueMembership, LeagueStandings } from "@/lib/leagues";
import { fetchMyLeagues, fetchStandings } from "@/lib/leaguesSource";
import type { Season } from "@/lib/types";

import CreateLeagueForm from "./CreateLeagueForm";
import JoinLeagueForm from "./JoinLeagueForm";
import LeagueCard from "./LeagueCard";
import LeagueDetails from "./LeagueDetails";

type Mode = "create" | "join" | null;

function PlusIcon() {
  return (
    <svg viewBox="0 0 20 20" aria-hidden className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
      <path d="M10 4v12M4 10h12" />
    </svg>
  );
}

function KeyIcon() {
  return (
    <svg viewBox="0 0 20 20" aria-hidden className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="7" cy="10" r="3.5" />
      <path d="M10.5 10H17M14.5 10v2.5M17 10v2" />
    </svg>
  );
}

function EmptyLeagues({ reason, onCreate, onJoin }: { reason: string; onCreate: () => void; onJoin: () => void }) {
  return (
    <div className="panel relative overflow-hidden rounded-3xl px-5 py-10 text-center">
      <div aria-hidden className="pointer-events-none absolute inset-x-0 -top-24 mx-auto h-48 w-[28rem] max-w-full rounded-full bg-royal-500/20 blur-3xl" />
      <svg viewBox="0 0 64 64" aria-hidden className="relative mx-auto h-16 w-16 text-royal-400">
        <circle cx="32" cy="32" r="22" fill="currentColor" opacity=".12" />
        <circle cx="32" cy="32" r="22" fill="none" stroke="currentColor" strokeWidth="2" />
        <path d="M32 21l7 5-2.7 8.3h-8.6L25 26z" fill="currentColor" opacity=".7" />
        <path d="M32 10v11M39 26l10-4M36.3 34.3l6.5 8.7M27.7 34.3l-6.5 8.7M25 26l-10-4" stroke="currentColor" strokeWidth="2" />
      </svg>
      <h2 className="relative mt-3 text-xl font-extrabold">עדיין אין ליגות להצגה</h2>
      <p className="relative mx-auto mt-1.5 max-w-md text-sm text-slate-300">
        {reason} בינתיים אפשר לנסות את טופס יצירת הליגה ולראות תצוגה מקדימה, או לבדוק קוד הזמנה. שום דבר לא יישמר.
      </p>
      <div className="relative mt-5 flex flex-col justify-center gap-2 sm:flex-row">
        <button type="button" onClick={onCreate} className="inline-flex items-center justify-center gap-2 rounded-xl bg-royal-500 px-5 py-2.5 text-sm font-bold text-white shadow-lg shadow-royal-600/30 hover:bg-royal-400">
          <PlusIcon />
          יצירת ליגה
        </button>
        <button type="button" onClick={onJoin} className="inline-flex items-center justify-center gap-2 rounded-xl bg-white/5 px-5 py-2.5 text-sm font-bold text-white ring-1 ring-white/15 hover:bg-white/10">
          <KeyIcon />
          הצטרפות לליגה
        </button>
      </div>
    </div>
  );
}

export default function Leagues() {
  const [leagues, setLeagues] = useState<LeagueDataState<LeagueMembership[]> | null>(null);
  const [season, setSeason] = useState<Season | null>(null);
  const [mode, setMode] = useState<Mode>(null);
  const [openLeague, setOpenLeague] = useState<{ membership: LeagueMembership; standings: LeagueDataState<LeagueStandings> } | null>(null);

  useEffect(() => {
    let active = true;
    fetchMyLeagues().then((state) => active && setLeagues(state));
    // Matchday list for the standings switch; the page still works without it.
    const controller = new AbortController();
    api.season(controller.signal).then(
      (s) => active && setSeason(s),
      () => undefined,
    );
    return () => {
      active = false;
      controller.abort();
    };
  }, []);

  const openStandings = (membership: LeagueMembership) => {
    fetchStandings(membership.league.id).then((standings) => setOpenLeague({ membership, standings }));
  };

  const actionClass = (active: boolean) =>
    `inline-flex flex-1 items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-bold transition-colors sm:flex-none ${
      active ? "bg-royal-500 text-white shadow-lg shadow-royal-600/30" : "bg-white/5 text-white ring-1 ring-white/15 hover:bg-white/10"
    }`;

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-3xl font-extrabold tracking-tight">ליגות</h1>
          <p className="mt-1 text-sm text-slate-400">התחרו מול חברים בליגות פרטיות וציבוריות לאורך עונת ליגת האלופות.</p>
        </div>
        <div className="flex w-full gap-2 sm:w-auto">
          <button type="button" aria-pressed={mode === "create"} onClick={() => setMode(mode === "create" ? null : "create")} className={actionClass(mode === "create")}>
            <PlusIcon />
            יצירת ליגה
          </button>
          <button type="button" aria-pressed={mode === "join"} onClick={() => setMode(mode === "join" ? null : "join")} className={actionClass(mode === "join")}>
            <KeyIcon />
            הצטרפות לליגה
          </button>
        </div>
      </div>

      <p className="flex items-start gap-2 rounded-2xl bg-royal-500/10 px-3 py-2.5 text-xs text-slate-200 ring-1 ring-royal-400/25">
        <span aria-hidden className="mt-px font-bold text-royal-400">i</span>
        ליגות עדיין אינן נשמרות: אין כרגע חשבונות משתמש או שמירת ליגות בשרת. הטפסים בדף זה פועלים מקומית לצורך תצוגה מקדימה בלבד.
      </p>

      {mode === "create" && (
        <CreateLeagueForm rounds={season?.rounds ?? null} currentRoundId={season?.current_round_id ?? null} onClose={() => setMode(null)} />
      )}
      {mode === "join" && <JoinLeagueForm onClose={() => setMode(null)} />}

      <section aria-labelledby="my-leagues-title" className="space-y-3">
        <h2 id="my-leagues-title" className="flex items-center gap-2 text-sm font-bold text-slate-200">
          <span aria-hidden className="h-4 w-1 rounded-full bg-royal-500" />
          הליגות שלי
        </h2>
        {leagues === null ? (
          <div className="panel h-48 animate-pulse rounded-3xl" aria-busy="true" aria-label="טוען ליגות" />
        ) : leagues.status === "unavailable" ? (
          <EmptyLeagues reason={leagues.reason} onCreate={() => setMode("create")} onJoin={() => setMode("join")} />
        ) : leagues.data.length === 0 ? (
          <EmptyLeagues reason="עדיין לא הצטרפת לאף ליגה." onCreate={() => setMode("create")} onJoin={() => setMode("join")} />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {leagues.data.map((m) => (
              <LeagueCard key={m.league.id} membership={m} onOpen={() => openStandings(m)} />
            ))}
          </div>
        )}
      </section>

      {openLeague && (
        <LeagueDetails
          name={openLeague.membership.league.name}
          description={openLeague.membership.league.description}
          type={openLeague.membership.league.type}
          participantCount={openLeague.membership.league.participant_count}
          standings={openLeague.standings}
          rounds={season?.rounds ?? null}
          currentRoundId={season?.current_round_id ?? null}
        />
      )}
    </section>
  );
}
