"use client";

import { useEffect, useState } from "react";

import Icon from "@/components/ui/Icon";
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
    <section className="border-t border-ink-700 pt-3">
      <h3 className="display mb-2 text-lg">{title}</h3>
      {children}
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="text-sm text-ink-300">{children}</p>;
}

function Card({ color, title }: { color: "yellow" | "red"; title: string }) {
  return (
    <span
      role="img"
      aria-label={title}
      title={title}
      className={`inline-block h-3.5 w-2.5 shrink-0 rounded-[2px] ${color === "yellow" ? "bg-[#f7d23e]" : "bg-foul"}`}
    />
  );
}

function Ball({ own = false }: { own?: boolean }) {
  return (
    <span title={own ? "שער עצמי" : "שער"} className={own ? "text-foul" : "text-snow"}>
      <Icon name="ball" className="h-4 w-4" label={own ? "שער עצמי" : "שער"} />
    </span>
  );
}

const times = (n: number | null) => (n === null ? " (מספר לא ידוע)" : n > 1 ? ` ×${n}` : "");

function ScorerList({ lines }: { lines: ScorerLine[] }) {
  if (lines.length === 0) return <p className="text-xs text-ink-400">—</p>;
  return (
    <ul className="space-y-1">
      {lines.map((s) => (
        <li key={`${s.player.player_id}-${s.ownGoal}`} className="flex items-start gap-1.5 text-sm">
          <Ball own={s.ownGoal} />
          <span className="min-w-0">
            {playerName(s.player)}
            <span className="num text-ink-300">{times(s.count)}</span>
            {s.ownGoal && <span className="text-xs text-ink-300"> (שער עצמי)</span>}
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
            <p className="mb-1.5 flex items-center gap-1.5 truncate text-xs font-bold text-ink-300">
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
  if (players.length === 0) return <p className="text-xs text-ink-400">{empty}</p>;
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
    <li className="flex min-h-9 items-center gap-2 px-1 py-1">
      <span className="w-12 shrink-0 text-2xs font-bold text-ink-300">
        {p.position ? POSITION_LABEL[p.position] : "—"}
      </span>
      <span className="min-w-0 flex-1 truncate text-sm font-medium">
        {playerName(p)}
        {p.appearance_status === "uncertain" && (
          <span className="ms-1 text-xs text-amber" title="ההשתתפות במשחק לא אומתה מול נתוני ספורט 5">
            (לא מאומת)
          </span>
        )}
      </span>
      <span className="flex shrink-0 items-center gap-1 text-xs">
        {Array.from({ length: p.goals ?? 0 }, (_, i) => <Ball key={`g${i}`} />)}
        {Array.from({ length: p.own_goals ?? 0 }, (_, i) => <Ball key={`o${i}`} own />)}
        {(p.assists ?? 0) > 0 && (
          <span title="בישולים" className="font-bold text-spark-hi">
            ב{(p.assists ?? 0) > 1 ? <span className="tabular-nums">×{p.assists}</span> : null}
          </span>
        )}
        {Array.from({ length: p.yellow_cards ?? 0 }, (_, i) => <Card key={`y${i}`} color="yellow" title="כרטיס צהוב" />)}
        {Array.from({ length: p.red_cards ?? 0 }, (_, i) => <Card key={`r${i}`} color="red" title="כרטיס אדום" />)}
        {unknown && <span title="חלק מנתוני השחקן אינם זמינים" className="text-ink-400">?</span>}
      </span>
      <span className="w-10 shrink-0 text-end text-sm text-ink-300" title="דקות משחק">
        {p.minutes !== null ? (
          <>
            <span className="num">{p.minutes}</span>׳
          </>
        ) : (
          "—"
        )}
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
      <div role="tablist" aria-label="בחירת קבוצה" className="mb-3 grid grid-cols-2 gap-px overflow-hidden rounded-md border border-ink-600 bg-ink-600">
        {(["a", "b"] as const).map((s) => {
          const t = s === "a" ? home : away;
          return (
            <button
              key={s}
              type="button"
              role="tab"
              aria-selected={side === s}
              onClick={() => setSide(s)}
              className={`flex min-h-11 min-w-0 items-center justify-center gap-1.5 px-2 py-2 text-sm font-bold transition-colors ${
                side === s ? "bg-royal-600 text-white" : "bg-ink-900 text-ink-200 hover:bg-ink-800"
              }`}
            >
              <ClubBadge team={t} size={20} />
              <span className="truncate">{t?.name ?? "—"}</span>
            </button>
          );
        })}
      </div>
      <h4 className="mb-1 text-sm font-bold text-ink-200">
        הרכב פותח <span className="num">({starters.length})</span>
      </h4>
      {starters.length ? (
        <ul className="divide-y divide-ink-800">{starters.map((p) => <PlayerRow key={p.player_id} p={p} />)}</ul>
      ) : (
        <Empty>ההרכב הפותח אינו זמין.</Empty>
      )}
      {starters.length > 0 && starters.length !== 11 && (
        <p className="mt-1 text-xs text-amber">ההרכב בנתוני ספורט 5 אינו מלא.</p>
      )}
      <h4 className="mb-1 mt-4 text-sm font-bold text-ink-200">נכנסו מהספסל</h4>
      {subs.length ? <ul className="divide-y divide-ink-800">{subs.map((p) => <PlayerRow key={p.player_id} p={p} />)}</ul> : <Empty>לא נרשמו מחליפים שעלו למגרש.</Empty>}
    </Section>
  );
}

function Body({ detail, home, away }: { detail: MatchDetail; home: Team | undefined; away: Team | undefined }) {
  const { fixture, players } = detail;
  const forSide = (s: "a" | "b") => players.filter((p) => p.team_id === (s === "a" ? fixture.team_a_id : fixture.team_b_id));
  const has = (p: MatchPlayer, k: "assists" | "yellow_cards" | "red_cards" | "penalties_missed" | "penalties_saved") => (p[k] ?? 0) > 0;
  const penalties = players.some((p) => has(p, "penalties_missed") || has(p, "penalties_saved"));

  return (
    <div className="space-y-4">
      <Section title="שערים">
        <TwoTeams
          home={home}
          away={away}
          render={(s) => <ScorerList lines={scorersFor(s === "a" ? fixture.team_a_id : fixture.team_b_id, players)} />}
        />
        {detail.goals_match_score === false && (
          <p className="notice notice-warn mt-2 text-xs">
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
                  {(p.assists ?? 0) > 1 && <span className="num text-ink-300">×{p.assists}</span>}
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
                    <span className="text-xs text-ink-300">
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
      <p className="px-1 text-xs leading-relaxed text-ink-400">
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
    <div className="space-y-4">
      <header className="band rounded-md p-4">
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
              <span className="num text-5xl font-extrabold leading-none">{kickoff !== null ? formatKickoffTime(kickoff) : "--:--"}</span>
            )}
            <ShootoutNote fixture={fixture} />
            <span className={`stamp ${status === "finished" ? "text-snow-dim" : STATUS_STYLE[status]}`}>{STATUS_LABEL[status]}</span>
          </div>
        </div>
        <p className="mt-3 text-center text-xs text-snow/80">
          ליגת האלופות{matchdayIndex !== null && <> · מחזור <span className="num">{matchdayIndex}</span></>} ·{" "}
          {kickoff !== null ? (
            <>
              שריקת פתיחה: <span className="num">{formatDateTime(kickoff)}</span> (שעון ישראל)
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
          <div className="skeleton h-24" />
          <div className="skeleton h-64" />
        </div>
      ) : "error" in current ? (
        <Section title="פרטי המשחק">
          <p role="alert" className="text-sm text-[#ffd9d9]">לא ניתן לטעון את פרטי המשחק: {current.error}</p>
          <button
            type="button"
            onClick={() => {
              setLoaded(null);
              setAttempt((n) => n + 1);
            }}
            className="btn btn-primary mt-3"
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
