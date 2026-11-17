"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { POSITION_LABEL } from "@/lib/format";
import { formatKickoffTime, scorersFor, STATUS_LABEL, type MatchStatus, type ScorerLine } from "@/lib/matches";
import { formatDateTime, sport5TimeToMs } from "@/lib/time";
import type { Fixture, MatchDetail, MatchPlayer, Team } from "@/lib/types";

import ClubBadge from "./ClubBadge";
import { STATUS_STYLE, Score, ShootoutNote } from "./MatchCard";

type Loaded = { id: number; detail: MatchDetail } | { id: number; error: string };

const playerName = (p: MatchPlayer) => p.name ?? "שחקן לא מזוהה";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl bg-white/[0.03] p-3 ring-1 ring-white/10">
      <h3 className="mb-2 text-sm font-bold text-white">{title}</h3>
      {children}
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="text-sm text-slate-400">{children}</p>;
}

function Card({ color, title }: { color: "yellow" | "red"; title: string }) {
  return (
    <span
      role="img"
      aria-label={title}
      title={title}
      className={`inline-block h-3.5 w-2.5 shrink-0 rounded-[2px] ${color === "yellow" ? "bg-yellow-300" : "bg-rose-500"}`}
    />
  );
}

function Ball({ own = false }: { own?: boolean }) {
  return (
    <span role="img" aria-label={own ? "שער עצמי" : "שער"} title={own ? "שער עצמי" : "שער"} className={own ? "opacity-60 grayscale" : ""}>
      ⚽
    </span>
  );
}

const times = (n: number | null) => (n === null ? " (מספר לא ידוע)" : n > 1 ? ` ×${n}` : "");

function ScorerList({ lines }: { lines: ScorerLine[] }) {
  if (lines.length === 0) return <p className="text-xs text-slate-500">—</p>;
  return (
    <ul className="space-y-1">
      {lines.map((s) => (
        <li key={`${s.player.player_id}-${s.ownGoal}`} className="flex items-start gap-1.5 text-sm">
          <Ball own={s.ownGoal} />
          <span className="min-w-0">
            {playerName(s.player)}
            <span className="tabular-nums text-slate-400">{times(s.count)}</span>
            {s.ownGoal && <span className="text-xs text-slate-400"> (שער עצמי)</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Two columns that follow the card: home (team A) on the right in RTL, away on the left. */
function TwoTeams({ home, away, render }: { home: Team | undefined; away: Team | undefined; render: (teamId: "a" | "b") => React.ReactNode }) {
  return (
    <div className="grid grid-cols-2 gap-3">
      {(["a", "b"] as const).map((side) => {
        const team = side === "a" ? home : away;
        return (
          <div key={side} className="min-w-0">
            <p className="mb-1.5 flex items-center gap-1.5 truncate text-xs font-semibold text-slate-400">
              <ClubBadge team={team} size={18} />
              <span className="truncate">{team?.name ?? "—"}</span>
            </p>
            {render(side)}
          </div>
        );
      })}
    </div>
  );
}

function EventList({ players, empty, render }: { players: MatchPlayer[]; empty: string; render: (p: MatchPlayer) => React.ReactNode }) {
  if (players.length === 0) return <p className="text-xs text-slate-500">{empty}</p>;
  return (
    <ul className="space-y-1">
      {players.map((p) => (
        <li key={p.player_id} className="flex items-center gap-1.5 text-sm">
          {render(p)}
        </li>
      ))}
    </ul>
  );
}

function PlayerRow({ p }: { p: MatchPlayer }) {
  const unknown = [p.goals, p.own_goals, p.assists, p.yellow_cards, p.red_cards].some((v) => v === null);
  return (
    <li className="flex items-center gap-2 rounded-xl px-2 py-1.5 odd:bg-white/[0.03]">
      <span className="w-12 shrink-0 rounded-md bg-white/5 py-0.5 text-center text-[11px] font-semibold text-slate-300">
        {p.position ? POSITION_LABEL[p.position] : "—"}
      </span>
      <span className="min-w-0 flex-1 truncate text-sm font-medium">
        {playerName(p)}
        {p.appearance_status === "uncertain" && (
          <span className="ms-1 text-xs text-amber-300" title="ההשתתפות במשחק לא אומתה מול נתוני ספורט 5">
            (לא מאומת)
          </span>
        )}
      </span>
      <span className="flex shrink-0 items-center gap-1 text-xs">
        {Array.from({ length: p.goals ?? 0 }, (_, i) => <Ball key={`g${i}`} />)}
        {Array.from({ length: p.own_goals ?? 0 }, (_, i) => <Ball key={`o${i}`} own />)}
        {(p.assists ?? 0) > 0 && (
          <span title="בישולים" className="rounded bg-royal-500/25 px-1 font-bold text-royal-400">
            ב{(p.assists ?? 0) > 1 ? <span className="tabular-nums">×{p.assists}</span> : null}
          </span>
        )}
        {Array.from({ length: p.yellow_cards ?? 0 }, (_, i) => <Card key={`y${i}`} color="yellow" title="כרטיס צהוב" />)}
        {Array.from({ length: p.red_cards ?? 0 }, (_, i) => <Card key={`r${i}`} color="red" title="כרטיס אדום" />)}
        {unknown && <span title="חלק מנתוני השחקן אינם זמינים" className="text-slate-500">?</span>}
      </span>
      <span className="w-9 shrink-0 text-end text-xs tabular-nums text-slate-400" title="דקות משחק">
        {p.minutes !== null ? `${p.minutes}׳` : "—"}
      </span>
    </li>
  );
}

function Lineups({ detail, home, away }: { detail: MatchDetail; home: Team | undefined; away: Team | undefined }) {
  const [side, setSide] = useState<"a" | "b">("a");
  const teamId = side === "a" ? detail.fixture.team_a_id : detail.fixture.team_b_id;
  const team = detail.players.filter((p) => p.team_id === teamId);
  const starters = team.filter((p) => p.started);
  const subs = team.filter((p) => !p.started);
  return (
    <Section title="הרכבים">
      <div role="tablist" aria-label="בחירת קבוצה" className="mb-3 grid grid-cols-2 gap-1 rounded-xl bg-navy-950/60 p-1">
        {(["a", "b"] as const).map((s) => {
          const t = s === "a" ? home : away;
          return (
            <button
              key={s}
              type="button"
              role="tab"
              aria-selected={side === s}
              onClick={() => setSide(s)}
              className={`flex min-w-0 items-center justify-center gap-1.5 rounded-lg px-2 py-2 text-sm font-semibold transition-colors ${
                side === s ? "bg-royal-500 text-white" : "text-slate-300 hover:bg-white/5"
              }`}
            >
              <ClubBadge team={t} size={20} />
              <span className="truncate">{t?.name ?? "—"}</span>
            </button>
          );
        })}
      </div>
      <h4 className="mb-1 text-xs font-semibold text-slate-400">
        הרכב פותח <span className="tabular-nums">({starters.length})</span>
      </h4>
      {starters.length ? (
        <ul className="space-y-0.5">{starters.map((p) => <PlayerRow key={p.player_id} p={p} />)}</ul>
      ) : (
        <Empty>ההרכב הפותח אינו זמין.</Empty>
      )}
      {starters.length > 0 && starters.length !== 11 && (
        <p className="mt-1 text-xs text-amber-300">ההרכב בנתוני ספורט 5 אינו מלא.</p>
      )}
      <h4 className="mb-1 mt-3 text-xs font-semibold text-slate-400">נכנסו מהספסל</h4>
      {subs.length ? <ul className="space-y-0.5">{subs.map((p) => <PlayerRow key={p.player_id} p={p} />)}</ul> : <Empty>לא נרשמו מחליפים שעלו למגרש.</Empty>}
    </Section>
  );
}

function Body({ detail, home, away }: { detail: MatchDetail; home: Team | undefined; away: Team | undefined }) {
  const { fixture, players } = detail;
  const forSide = (s: "a" | "b") => players.filter((p) => p.team_id === (s === "a" ? fixture.team_a_id : fixture.team_b_id));
  const has = (p: MatchPlayer, k: "assists" | "yellow_cards" | "red_cards" | "penalties_missed" | "penalties_saved") => (p[k] ?? 0) > 0;
  const penalties = players.some((p) => has(p, "penalties_missed") || has(p, "penalties_saved"));

  return (
    <div className="space-y-3">
      <Section title="שערים">
        <TwoTeams
          home={home}
          away={away}
          render={(s) => <ScorerList lines={scorersFor(s === "a" ? fixture.team_a_id : fixture.team_b_id, players)} />}
        />
        {detail.goals_match_score === false && (
          <p className="mt-2 rounded-lg bg-amber-400/10 px-2 py-1.5 text-xs text-amber-200">
            רשימת המבקיעים אינה מתיישבת במלואה עם התוצאה: ייתכן שחלק מאירועי המשחק חסרים בנתוני ספורט 5.
          </p>
        )}
      </Section>
      <Section title="בישולים">
        <TwoTeams
          home={home}
          away={away}
          render={(s) => (
            <EventList
              players={forSide(s).filter((p) => has(p, "assists"))}
              empty="—"
              render={(p) => (
                <>
                  <span className="min-w-0 truncate">{playerName(p)}</span>
                  {(p.assists ?? 0) > 1 && <span className="tabular-nums text-slate-400">×{p.assists}</span>}
                </>
              )}
            />
          )}
        />
      </Section>
      <Section title="כרטיסים">
        <TwoTeams
          home={home}
          away={away}
          render={(s) => (
            <EventList
              players={forSide(s).filter((p) => has(p, "yellow_cards") || has(p, "red_cards"))}
              empty="—"
              render={(p) => (
                <>
                  {Array.from({ length: p.yellow_cards ?? 0 }, (_, i) => <Card key={`y${i}`} color="yellow" title="כרטיס צהוב" />)}
                  {Array.from({ length: p.red_cards ?? 0 }, (_, i) => <Card key={`r${i}`} color="red" title="כרטיס אדום" />)}
                  <span className="min-w-0 truncate">{playerName(p)}</span>
                </>
              )}
            />
          )}
        />
      </Section>
      {penalties && (
        <Section title="פנדלים">
          <TwoTeams
            home={home}
            away={away}
            render={(s) => (
              <EventList
                players={forSide(s).filter((p) => has(p, "penalties_missed") || has(p, "penalties_saved"))}
                empty="—"
                render={(p) => (
                  <span className="min-w-0 truncate">
                    {playerName(p)}{" "}
                    <span className="text-xs text-slate-400">
                      {has(p, "penalties_saved") ? "(עצר פנדל)" : "(החמיץ פנדל)"}
                    </span>
                  </span>
                )}
              />
            )}
          />
        </Section>
      )}
      <Lineups detail={detail} home={home} away={away} />
      <p className="px-1 text-[11px] leading-relaxed text-slate-500">
        הנתונים מבוססים על ההרכבים ואירועי המשחק של ספורט 5. דקות האירועים, צמדי החילופים ושחקני ספסל שלא עלו למגרש אינם זמינים.
      </p>
    </div>
  );
}

export default function MatchDetails({
  fixture,
  home,
  away,
  status,
  matchdayIndex,
}: {
  fixture: Fixture;
  home: Team | undefined;
  away: Team | undefined;
  status: MatchStatus;
  matchdayIndex: number | null;
}) {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [attempt, setAttempt] = useState(0);
  const kickoff = sport5TimeToMs(fixture.kickoff);
  const finished = status === "finished";

  useEffect(() => {
    if (!finished) return; // details exist only for finished matches
    const controller = new AbortController();
    api.match(fixture.id, controller.signal).then(
      (detail) => setLoaded({ id: fixture.id, detail }),
      (err: unknown) => {
        if (!controller.signal.aborted) setLoaded({ id: fixture.id, error: err instanceof Error ? err.message : "שגיאה לא ידועה" });
      },
    );
    return () => controller.abort();
  }, [fixture.id, finished, attempt]);

  const current = loaded?.id === fixture.id ? loaded : null;

  return (
    <div className="space-y-3">
      <header className="relative overflow-hidden rounded-2xl bg-gradient-to-bl from-royal-600/50 via-navy-800 to-navy-900 p-4 ring-1 ring-white/10">
        <p className="mb-3 text-center text-xs font-semibold text-royal-400">
          ליגת האלופות{matchdayIndex !== null && <> · מחזור <span className="tabular-nums">{matchdayIndex}</span></>}
        </p>
        <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2">
          {[home, away].map((team, i) => (
            <div key={i} className={`flex min-w-0 flex-col items-center gap-2 text-center ${i === 1 ? "order-3" : ""}`}>
              <ClubBadge team={team} size={56} />
              <span className="line-clamp-2 text-sm font-bold leading-tight">{team?.name ?? "קבוצה לא ידועה"}</span>
            </div>
          ))}
          <div className="order-2 flex flex-col items-center gap-1.5">
            {finished ? (
              <Score fixture={fixture} size="lg" />
            ) : (
              <span className="text-3xl font-extrabold tabular-nums">{kickoff !== null ? formatKickoffTime(kickoff) : "--:--"}</span>
            )}
            <ShootoutNote fixture={fixture} />
            <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${STATUS_STYLE[status]}`}>{STATUS_LABEL[status]}</span>
          </div>
        </div>
        <p className="mt-3 text-center text-xs text-slate-300">
          {kickoff !== null ? (
            <>
              שריקת פתיחה: <span className="tabular-nums">{formatDateTime(kickoff)}</span> (שעון ישראל)
            </>
          ) : (
            "מועד המשחק טרם נקבע"
          )}
        </p>
      </header>

      {!finished ? (
        <Section title="פרטי המשחק">
          <Empty>
            {status === "awaiting"
              ? "המשחק החל, אך התוצאה ופרטי המשחק טרם עודכנו בנתונים."
              : status === "unknown"
                ? "מצב המשחק אינו ידוע, ולכן פרטי המשחק אינם זמינים."
                : "הרכבים, מבקיעים וכרטיסים יוצגו לאחר סיום המשחק ועדכון הנתונים."}
          </Empty>
        </Section>
      ) : current === null ? (
        <div className="space-y-3" aria-busy="true" aria-label="טוען את פרטי המשחק">
          <div className="h-24 animate-pulse rounded-2xl bg-white/5" />
          <div className="h-64 animate-pulse rounded-2xl bg-white/5" />
        </div>
      ) : "error" in current ? (
        <Section title="פרטי המשחק">
          <p role="alert" className="text-sm text-rose-200">לא ניתן לטעון את פרטי המשחק: {current.error}</p>
          <button
            type="button"
            onClick={() => {
              setLoaded(null);
              setAttempt((n) => n + 1);
            }}
            className="mt-3 rounded-xl bg-royal-500 px-4 py-2 text-sm font-semibold text-white hover:bg-royal-400"
          >
            ניסיון נוסף
          </button>
        </Section>
      ) : !current.detail.lineups_available ? (
        <Section title="פרטי המשחק">
          <Empty>ההרכבים ואירועי המשחק אינם זמינים עדיין עבור משחק זה.</Empty>
        </Section>
      ) : (
        <Body detail={current.detail} home={home} away={away} />
      )}
    </div>
  );
}
