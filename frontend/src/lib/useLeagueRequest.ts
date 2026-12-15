"use client";

import { useEffect, useRef, useState } from "react";

import { LeagueApiError } from "./leaguesSource";

export function useLeagueRequest(onExpired: () => void) {
  const active = useRef<AbortController | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<LeagueApiError | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function run<T>(request: (signal: AbortSignal) => Promise<T>, success: (value: T) => void) {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError(null);
    try {
      const value = await request(controller.signal);
      if (!controller.signal.aborted) success(value);
    } catch (reason) {
      if (!controller.signal.aborted) {
        const failure = reason instanceof LeagueApiError ? reason : new LeagueApiError("הפעולה לא הושלמה. נסו שוב.", null);
        setError(failure);
        if (failure.status === 401) onExpired();
      }
    } finally {
      if (!controller.signal.aborted) {
        active.current = null;
        setBusy(false);
      }
    }
  }
  return { busy, error, run };
}
