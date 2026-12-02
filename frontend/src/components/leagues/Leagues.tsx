"use client";

import { useEffect, useState } from "react";

import Icon from "@/components/ui/Icon";
import { api } from "@/lib/api";
import type { LeagueDataState, LeagueMembership, LeagueStandings } from "@/lib/leagues";
import { fetchMyLeagues, fetchStandings } from "@/lib/leaguesSource";
import type { Season } from "@/lib/types";

import CreateLeagueForm from "./CreateLeagueForm";
import JoinLeagueForm from "./JoinLeagueForm";
import LeagueCard from "./LeagueCard";
import LeagueDetails from "./LeagueDetails";

type Mode = "create" | "join" | null;

function KeyIcon() {
  return (
    <svg viewBox="0 0 20 20" aria-hidden className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="7" cy="10" r="3.5" />
      <path d="M10.5 10H17M14.5 10v2.5M17 10v2" />
    </svg>
  );
}

/** No leagues yet: the create/join actions sit in the page header just above. */
function EmptyLeagues({ reason }: { reason: string }) {
  return (
    <div className="rounded-md border border-ink-700 p-5 sm:p-6">
      <div className="flex items-start gap-4">
        <Icon name="leagues" className="mt-1 h-7 w-7 text-spark-hi" />
        <div className="min-w-0">
          <h3 className="text-xl font-extrabold">עדיין אין ליגות להצגה</h3>
          <p className="mt-1 max-w-xl text-sm leading-relaxed text-ink-300">{reason}</p>
        </div>
      </div>
      <dl className="mt-5 grid gap-4 border-t border-ink-700 pt-5 sm:grid-cols-3 sm:gap-6">
        <div>
          <dt className="text-sm font-bold text-snow">יצירת ליגה</dt>
          <dd className="mt-1 text-sm leading-relaxed text-ink-300">מלאו שם, תיאור וסוג ליגה וראו תצוגה מקדימה של דף הליגה. הטיוטה אינה נשמרת.</dd>
        </div>
        <div>
          <dt className="text-sm font-bold text-snow">הצטרפות לליגה</dt>
          <dd className="mt-1 text-sm leading-relaxed text-ink-300">בדקו שקוד ההזמנה שקיבלתם בפורמט תקין. הקוד עדיין אינו נבדק מול ליגה קיימת.</dd>
        </div>
        <div>
          <dt className="text-sm font-bold text-snow">בהמשך</dt>
          <dd className="mt-1 text-sm leading-relaxed text-ink-300">עם חשבונות משתמש ושמירת ליגות, הליגות שלכם והטבלאות יופיעו כאן.</dd>
        </div>
      </dl>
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

  const actionClass = (primary: boolean, active: boolean) =>
    `btn flex-1 sm:flex-none sm:px-5 ${primary ? "btn-primary" : "btn-ghost"} ${active ? "outline outline-2 outline-offset-2 outline-snow" : ""}`;

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="page-title">ליגות</h1>
          <p className="mt-2 text-sm text-ink-300">התחרו מול חברים בליגות פרטיות וציבוריות לאורך עונת ליגת האלופות.</p>
        </div>
        <div className="flex w-full gap-2 sm:w-auto">
          <button type="button" aria-pressed={mode === "create"} onClick={() => setMode(mode === "create" ? null : "create")} className={actionClass(true, mode === "create")}>
            <Icon name="plus" className="h-4 w-4" />
            יצירת ליגה
          </button>
          <button type="button" aria-pressed={mode === "join"} onClick={() => setMode(mode === "join" ? null : "join")} className={actionClass(false, mode === "join")}>
            <KeyIcon />
            הצטרפות לליגה
          </button>
        </div>
      </div>

      <p className="flex items-start gap-2 text-sm leading-relaxed text-ink-300">
        <Icon name="info" className="mt-0.5 h-4 w-4 text-ink-400" />
        <span>
          <strong className="font-bold text-snow">מקומי בלבד.</strong> ליגות עדיין אינן נשמרות: אין כרגע חשבונות משתמש או שמירת ליגות בשרת. הטפסים בדף זה
          פועלים מקומית לצורך תצוגה מקדימה בלבד.
        </span>
      </p>

      {mode === "create" && (
        <CreateLeagueForm rounds={season?.rounds ?? null} currentRoundId={season?.current_round_id ?? null} onClose={() => setMode(null)} />
      )}
      {mode === "join" && <JoinLeagueForm onClose={() => setMode(null)} />}

      <section aria-labelledby="my-leagues-title" className="space-y-3">
        <h2 id="my-leagues-title" className="text-xl font-extrabold">
          הליגות שלי
        </h2>
        {leagues === null ? (
          <div className="skeleton h-64" aria-busy="true" aria-label="טוען ליגות" />
        ) : leagues.status === "unavailable" ? (
          <EmptyLeagues reason={leagues.reason} />
        ) : leagues.data.length === 0 ? (
          <EmptyLeagues reason="עדיין לא הצטרפת לאף ליגה." />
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
