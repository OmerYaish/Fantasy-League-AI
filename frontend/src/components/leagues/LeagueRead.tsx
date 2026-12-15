"use client";

import { useEffect, useState, type ReactNode } from "react";

import { LeagueApiError } from "@/lib/leaguesSource";

import LeagueErrorNotice from "./LeagueErrorNotice";

export default function LeagueRead<T>({ load, onExpired, onRevoked, children }: {
  load: (signal: AbortSignal) => Promise<T>; onExpired: () => void; onRevoked: () => void;
  children: (data: T) => ReactNode;
}) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ attempt: number; data: T; error?: never } | { attempt: number; error: LeagueApiError; data?: never } | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal).then(
      (data) => { if (!controller.signal.aborted) setResult({ attempt, data }); },
      (reason: unknown) => {
        if (controller.signal.aborted) return;
        const error = reason instanceof LeagueApiError ? reason : new LeagueApiError("לא ניתן לטעון את נתוני הליגה.", null);
        setResult({ attempt, error });
        if (error.status === 401) onExpired();
        else if (error.code === "league_not_found") onRevoked();
      },
    );
    return () => controller.abort();
  }, [attempt, load, onExpired, onRevoked]);
  if (result === null || result.attempt !== attempt) return <div className="skeleton h-32" aria-busy="true" aria-label="טוען נתוני ליגה" />;
  if (result.error) return (
    <div className="space-y-3">
      <LeagueErrorNotice error={result.error} />
      <button type="button" className="btn btn-ghost" onClick={() => setAttempt((n) => n + 1)}>ניסיון טעינה נוסף</button>
    </div>
  );
  return children(result.data);
}
