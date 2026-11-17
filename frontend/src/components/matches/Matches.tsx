"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import DetailsPanel from "@/components/myteam/DetailsPanel";
import { useNow } from "@/components/myteam/TransferCountdown";
import { api } from "@/lib/api";
import { groupByDate, matchdayDateRange, matchStatus, orderedRounds } from "@/lib/matches";
import type { Fixture, Season, Team } from "@/lib/types";

import MatchCard from "./MatchCard";
import MatchDetails from "./MatchDetails";
import MatchdayNav from "./MatchdayNav";

interface Data {
  season: Season;
  teams: Team[];
  fixtures: Fixture[];
}

type LoadState = { status: "loading" } | { status: "ready"; data: Data } | { status: "error"; message: string };

function count(n: number, one: string, many: string) {
  return n === 1 ? one : `${n} ${many}`;
}

export default function Matches() {
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const [roundId, setRoundId] = useState<number | null>(null); // null: the current matchday
  const [openId, setOpenId] = useState<number | null>(null);
  const now = useNow();

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    Promise.all([api.season(signal), api.teams(signal), api.fixtures(signal)])
      .then(([season, teams, fixtures]) => setState({ status: "ready", data: { season, teams, fixtures } }))
      .catch((err: unknown) => {
        if (!signal.aborted) setState({ status: "error", message: err instanceof Error ? err.message : "שגיאה לא ידועה" });
      });
    return () => controller.abort();
  }, [attempt]);

  const data = state.status === "ready" ? state.data : null;
  const rounds = useMemo(() => (data ? orderedRounds(data.season.rounds) : []), [data]);
  const clubs = useMemo(() => new Map((data?.teams ?? []).map((t) => [t.id, t])), [data]);
  const selectedRoundId = roundId ?? data?.season.current_round_id ?? null;
  const roundFixtures = useMemo(
    () => (data ? data.fixtures.filter((f) => f.round_id === selectedRoundId) : []),
    [data, selectedRoundId],
  );
  const groups = useMemo(() => groupByDate(roundFixtures), [roundFixtures]);
  const closeDetails = useCallback(() => setOpenId(null), []);

  if (state.status === "error") {
    return (
      <section className="space-y-4">
        <h1 className="text-3xl font-extrabold tracking-tight">משחקים</h1>
        <div role="alert" className="panel rounded-3xl p-6 text-center">
          <p className="font-semibold text-rose-200">לא ניתן לטעון את לוח המשחקים</p>
          <p className="mt-1 text-sm text-slate-400">{state.message}</p>
          <button
            type="button"
            onClick={() => {
              setState({ status: "loading" });
              setAttempt((n) => n + 1);
            }}
            className="mt-4 rounded-xl bg-royal-500 px-5 py-2 text-sm font-semibold text-white hover:bg-royal-400"
          >
            ניסיון נוסף
          </button>
        </div>
      </section>
    );
  }

  if (!data || selectedRoundId === null) {
    return (
      <section className="space-y-4" aria-busy="true" aria-label="טוען את לוח המשחקים">
        <h1 className="text-3xl font-extrabold tracking-tight">משחקים</h1>
        <div className="panel h-40 animate-pulse rounded-3xl" />
        <div className="grid gap-3 md:grid-cols-2">
          {Array.from({ length: 6 }, (_, i) => (
            <div key={i} className="panel h-28 animate-pulse rounded-2xl" />
          ))}
        </div>
      </section>
    );
  }

  const selectedRound = rounds.find((r) => r.id === selectedRoundId);
  const statuses = new Map(roundFixtures.map((f) => [f.id, matchStatus(f, now)]));
  const finishedCount = roundFixtures.filter((f) => f.is_finished).length;
  const summary = roundFixtures.length
    ? `${count(roundFixtures.length, "משחק אחד", "משחקים")} · ${finishedCount === roundFixtures.length ? "כולם הסתיימו" : finishedCount ? `${finishedCount} הסתיימו` : "טרם שוחקו"}`
    : "אין משחקים";
  const open = openId === null ? undefined : roundFixtures.find((f) => f.id === openId);

  return (
    <section className="space-y-4">
      <h1 className="text-3xl font-extrabold tracking-tight">משחקים</h1>
      <MatchdayNav
        rounds={rounds}
        selectedId={selectedRoundId}
        currentId={data.season.current_round_id}
        dateRange={matchdayDateRange(selectedRound, roundFixtures)}
        summary={summary}
        onSelect={(id) => {
          setRoundId(id);
          setOpenId(null);
        }}
      />

      <div className={`grid gap-4 ${open ? "lg:grid-cols-[minmax(0,1fr)_26rem]" : ""}`}>
        <div className="min-w-0 space-y-5">
          {groups.length === 0 ? (
            <div className="panel rounded-3xl p-6 text-center text-sm text-slate-400">לא נמצאו משחקים למחזור זה בנתונים.</div>
          ) : (
            groups.map((g) => (
              <section key={g.key} aria-labelledby={`day-${g.key}`}>
                <h2 id={`day-${g.key}`} className="mb-2 flex items-center gap-2 text-sm font-bold text-slate-200">
                  <span className="h-4 w-1 rounded-full bg-royal-500" aria-hidden />
                  {g.label}
                  <span className="text-xs font-medium text-slate-500">· {count(g.fixtures.length, "משחק אחד", "משחקים")}</span>
                </h2>
                <ul className={`grid gap-2.5 ${open ? "xl:grid-cols-1" : "md:grid-cols-2"}`}>
                  {g.fixtures.map((f) => (
                    <li key={f.id}>
                      <MatchCard
                        fixture={f}
                        home={clubs.get(f.team_a_id)}
                        away={clubs.get(f.team_b_id)}
                        status={statuses.get(f.id) ?? "unknown"}
                        selected={f.id === openId}
                        onOpen={() => setOpenId(f.id)}
                      />
                    </li>
                  ))}
                </ul>
              </section>
            ))
          )}
          <p className="text-center text-xs text-slate-500">כל המועדים מוצגים בשעון ישראל. הקבוצה הימנית בכל משחק היא המארחת.</p>
        </div>

        {open && (
          <DetailsPanel onClose={closeDetails} label="פרטי משחק">
            <MatchDetails
              key={open.id}
              fixture={open}
              home={clubs.get(open.team_a_id)}
              away={clubs.get(open.team_b_id)}
              status={statuses.get(open.id) ?? "unknown"}
              matchdayIndex={selectedRound?.index ?? null}
            />
          </DetailsPanel>
        )}
      </div>
    </section>
  );
}
