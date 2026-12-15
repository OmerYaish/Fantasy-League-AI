"use client";

import { useCallback, useEffect, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import { loginPageHref } from "@/lib/auth";
import { LeagueApiError, leaguesApi, type PrivateLeague } from "@/lib/leaguesSource";
import { useLeagueInvitation } from "@/lib/useLeagueInvitation";

import CreateLeagueForm from "./CreateLeagueForm";
import JoinLeagueForm from "./JoinLeagueForm";
import LeagueCard from "./LeagueCard";
import LeagueDetails from "./LeagueDetails";
import LeagueErrorNotice from "./LeagueErrorNotice";

type MyLeagues = { leagues: PrivateLeague[]; season_id: number };
type ListState = { data: MyLeagues; error?: never } | { error: LeagueApiError; data?: never };

function LeagueWorkspace({ pendingCode, remember, clearInvitation, onExpired }: {
  pendingCode: string | null; remember: (code: string) => string; clearInvitation: (expectedCode?: string) => void; onExpired: () => void;
}) {
  const [result, setResult] = useState<ListState | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [mode, setMode] = useState<"create" | "join" | null>(null);
  const [selected, setSelected] = useState<PrivateLeague | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const exit = useCallback((message: string) => {
    setSelected(null);
    setResult(null);
    setAttempt((n) => n + 1);
    setNotice(message);
  }, []);
  const changed = useCallback(() => setAttempt((n) => n + 1), []);
  const expired = useCallback(() => {
    setSelected(null);
    setResult(null);
    setMode(null);
    onExpired();
  }, [onExpired]);
  useEffect(() => {
    const controller = new AbortController();
    leaguesApi.mine(controller.signal).then(
      (data) => { if (!controller.signal.aborted) setResult({ data }); },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        const failure = error instanceof LeagueApiError ? error : new LeagueApiError("לא ניתן לטעון ליגות.", null);
        setResult({ error: failure });
        if (failure.status === 401) expired();
      },
    );
    return () => controller.abort();
  }, [attempt, expired]);
  const done = (league: PrivateLeague, joining: boolean, code?: string) => {
    setResult((old) => old?.data ? { data: { ...old.data, leagues: [...old.data.leagues.filter((item) => item.id !== league.id), league] } } : old);
    setAttempt((n) => n + 1);
    setMode(null);
    setSelected(league);
    setNotice(joining ? "ההצטרפות לליגה הושלמה." : "הליגה נוצרה. אפשר להזמין חברים.");
    if (joining) {
      try { clearInvitation(code); } catch { setNotice("ההצטרפות הושלמה, אך לא ניתן לנקות את ההזמנה השמורה בדפדפן."); }
    }
  };
  return (
    <div className="space-y-5">
      {notice && <p role="status" className="notice notice-success">{notice}</p>}
      {pendingCode && mode !== "join" && (
        <aside className="notice notice-warn block space-y-2">
          <p>מחכה לכם הזמנה לליגה. בדקו את הקוד ואשרו הצטרפות.</p>
          <button type="button" className="btn btn-primary" onClick={() => setMode("join")}>פתיחת ההזמנה</button>
        </aside>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="button" aria-pressed={mode === "create"} className="btn btn-primary flex-1 sm:flex-none" onClick={() => setMode("create")}>יצירת ליגה</button>
        <button type="button" aria-pressed={mode === "join"} className="btn btn-ghost flex-1 sm:flex-none" onClick={() => setMode("join")}>הצטרפות לליגה</button>
      </div>
      {mode === "create" && <CreateLeagueForm onCreated={(league) => done(league, false)} onClose={() => setMode(null)} onExpired={expired} />}
      {mode === "join" && <JoinLeagueForm initialCode={pendingCode} remember={remember} onJoined={(league, code) => done(league, true, code)} onClose={() => setMode(null)} onExpired={expired} />}
      <section aria-labelledby="my-leagues-title" className="space-y-3">
        <h2 id="my-leagues-title" className="text-xl font-extrabold">הליגות שלי</h2>
        {result === null ? <div className="skeleton h-32" aria-busy="true" aria-label="טוען ליגות" /> : result.error ? (
          <div className="space-y-3"><LeagueErrorNotice error={result.error} /><button type="button" className="btn btn-ghost" onClick={() => setAttempt((n) => n + 1)}>ניסיון טעינה נוסף</button></div>
        ) : result.data.leagues.length ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {result.data.leagues.map((league) => <LeagueCard key={league.id} league={league} onOpen={() => setSelected(league)} />)}
          </div>
        ) : <p className="sheet p-5 text-ink-300">עדיין אין לכם ליגות. צרו ליגה פרטית או הצטרפו באמצעות הזמנה.</p>}
      </section>
      {selected && <LeagueDetails key={selected.id} leagueId={selected.id} seasonId={selected.season_id}
        onChanged={changed} onExit={exit} onExpired={expired} onClose={() => setSelected(null)} />}
    </div>
  );
}

export default function Leagues() {
  const { state, refresh } = useAuth();
  const invitation = useLeagueInvitation();
  const [checkingSession, setCheckingSession] = useState(false);
  useEffect(() => {
    let active = true;
    let checking = false;
    const check = async () => {
      if (checking || document.visibilityState === "hidden") return;
      checking = true;
      setCheckingSession(true);
      try {
        await refresh();
      } finally {
        checking = false;
        if (active) setCheckingSession(false);
      }
    };
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      active = false;
      window.removeEventListener("focus", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, [refresh]);
  return (
    <section className="space-y-5">
      <header>
        <h1 className="page-title">ליגות</h1>
        <p className="mt-2 text-sm text-ink-300">ליגות פרטיות לחברים. הקבוצה שלכם משותפת לכל הליגות בעונה.</p>
      </header>
      {invitation.error && <p role="alert" className="notice notice-error">{invitation.error}</p>}
      {checkingSession && <p role="status" className="text-sm text-ink-300">בודקים את ההתחברות…</p>}
      <div hidden={checkingSession} inert={checkingSession}>
      {state.status === "authenticated" ? (
        <LeagueWorkspace key={state.user.id} pendingCode={invitation.code} remember={invitation.remember} clearInvitation={invitation.clear} onExpired={refresh} />
      ) : state.status === "loading" ? <div className="skeleton h-32" aria-busy="true" aria-label="בודקים התחברות" /> : state.status === "error" ? (
        <div className="notice notice-error block space-y-3">
          <p>לא ניתן לבדוק כרגע את ההתחברות.</p>
          <button type="button" className="btn btn-ghost" onClick={() => void refresh()}>ניסיון נוסף</button>
        </div>
      ) : (
        <div className="sheet space-y-4 p-5">
          <h2 className="text-xl font-bold">מתחרים יחד עם החברים</h2>
          <p className="text-sm text-ink-300">{invitation.code ? "ההזמנה נשמרה. התחברו עם Google כדי לבדוק ולאשר הצטרפות." : "התחברו עם Google ושמרו קבוצה כדי ליצור ליגה או להצטרף להזמנה."}</p>
          <a href={loginPageHref("/leagues")} className="btn btn-primary">התחברות עם Google</a>
        </div>
      )}
      </div>
    </section>
  );
}
