"use client";

import { useCallback, useEffect, useState } from "react";

import { api } from "@/lib/api";
import { readyState, type RoundPointsState } from "@/lib/pitchPoints";

type Entry = { ids: string; state: RoundPointsState };

/**
 * Official points of `playerIds` for each of `roundIds`, one request per round (never one per card).
 * Reloads when the rounds, the players or `refresh` change. While a reload is in flight the last loaded
 * values stay on screen; a failed reload keeps them too when they were for the same players.
 */
export function useRoundPoints(roundIds: readonly number[], playerIds: readonly number[], refresh: number) {
  const [loaded, setLoaded] = useState<Record<number, Entry>>({});
  const roundsKey = roundIds.join(",");
  const idsKey = [...new Set(playerIds)].sort((a, b) => a - b).join(",");

  useEffect(() => {
    if (!roundsKey || !idsKey) return;
    const ids = idsKey.split(",").map(Number);
    const controller = new AbortController();
    for (const rid of roundsKey.split(",").map(Number)) {
      api.roundPoints(rid, ids, controller.signal).then(
        (res) => setLoaded((prev) => ({ ...prev, [rid]: { ids: idsKey, state: readyState(ids, res) } })),
        () => {
          if (controller.signal.aborted) return;
          setLoaded((prev) => {
            const kept = prev[rid];
            if (kept && kept.ids === idsKey && kept.state.status === "ready") return prev;
            return { ...prev, [rid]: { ids: idsKey, state: { status: "error" } } };
          });
        },
      );
    }
    return () => controller.abort();
  }, [roundsKey, idsKey, refresh]);

  return useCallback(
    (roundId: number | null): RoundPointsState | undefined =>
      roundId === null ? undefined : loaded[roundId]?.state ?? { status: "loading" },
    [loaded],
  );
}
