"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import DetailsPanel from "@/components/myteam/DetailsPanel";
import { useNow } from "@/components/myteam/TransferCountdown";
import Icon from "@/components/ui/Icon";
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

/** Sets the digits of a heading as isolated tabular figures. */
function withNums(text: string) {
  return text.split(/(\d+)/).map((part, i) => (/^\d+$/.test(part) ? <span key={i} className="num text-[0.8em] font-bold">{part}</span> : part));
}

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
  const finishedRounds = useMemo(() => {
    const byRound = new Map<number, boolean>();
    for (const f of data?.fixtures ?? []) byRound.set(f.round_id, (byRound.get(f.round_id) ?? true) && f.is_finished);
    return new Set([...byRound].filter(([, done]) => done).map(([id]) => id));
  }, [data]);
  const closeDetails = useCallback(() => setOpenId(null), []);

  if (state.status === "error") {
    return (
      <section className="space-y-4">
        <h1 className="page-title">משחקים</h1>
        <div role="alert" className="sheet p-6 text-center">
          <Icon name="alert" className="mx-auto h-8 w-8 text-foul" />
          <p className="display mt-3 text-4xl">לא ניתן לטעון את לוח המשחקים</p>
          <p className="mt-2 text-sm text-ink-300">{state.message}</p>
          <button
            type="button"
            onClick={() => {
              setState({ status: "loading" });
              setAttempt((n) => n + 1);
            }}
            className="btn btn-primary mt-5"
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
        <h1 className="page-title">משחקים</h1>
        <div className="skeleton h-40" />
        <div className="grid gap-3 md:grid-cols-2">
          {Array.from({ length: 6 }, (_, i) => (
            <div key={i} className="skeleton h-28" />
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
    <section className="space-y-5">
      <h1 className="page-title">משחקים</h1>
      <MatchdayNav
        rounds={rounds}
        selectedId={selectedRoundId}
        currentId={data.season.current_round_id}
        dateRange={matchdayDateRange(selectedRound, roundFixtures)}
        summary={summary}
        finishedIds={finishedRounds}
        onSelect={(id) => {
          setRoundId(id);
          setOpenId(null);
        }}
      />

      <div className={`grid gap-6 ${open ? "lg:grid-cols-[minmax(0,1fr)_27rem]" : ""}`}>
        <div className={`min-w-0 space-y-8 ${open ? "" : "lg:mx-auto lg:w-full lg:max-w-3xl"}`}>
          {groups.length === 0 ? (
            <div className="rounded-md border border-ink-700 px-6 py-10 text-center">
              <Icon name="matches" className="mx-auto h-8 w-8 text-ink-500" />
              <p className="mt-2 font-semibold">לא נמצאו משחקים למחזור זה בנתונים.</p>
            </div>
          ) : (
            groups.map((g) => (
              <section key={g.key} aria-labelledby={`day-${g.key}`}>
                <h2 id={`day-${g.key}`} className="mb-2 flex items-baseline justify-between gap-3 px-1">
                  <span className="text-lg font-extrabold">{withNums(g.label)}</span>
                  <span className="text-sm text-ink-300">{count(g.fixtures.length, "משחק אחד", "משחקים")}</span>
                </h2>
                <ul className="surface divide-y divide-ink-700/80 overflow-hidden rounded-md border border-ink-700">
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
          <p className="text-center text-xs text-ink-400">כל המועדים מוצגים בשעון ישראל. הקבוצה הימנית בכל משחק היא המארחת.</p>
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
