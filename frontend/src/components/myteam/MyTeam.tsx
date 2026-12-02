"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import AddPlayersPanel from "@/components/players/AddPlayersPanel";
import Icon from "@/components/ui/Icon";
import Modal from "@/components/ui/Modal";
import PlayerDetails from "@/components/players/PlayerDetails";
import { api } from "@/lib/api";
import { cancelDraft, edit, initialDraft, isDirty, saveBlockers, saveDraft, transferSummary, type DraftState } from "@/lib/draft";
import { shortName } from "@/lib/format";
import { rulesFromSeason, type SlotTarget } from "@/lib/lineup";
import { addPlayer, moveToBench, moveToStarters, removePlayer, setCaptain, squadPlayerIds, swapWithStarter, validateSquad, type EditResult } from "@/lib/squad";
import { knownLockReason, matchdaySchedules, transferWindowState } from "@/lib/transferWindow";
import type { Fixture, Player, Season, Team } from "@/lib/types";

import Bench from "./Bench";
import EditControls from "./EditControls";
import Pitch from "./Pitch";
import SquadActions, { type SquadAction } from "./SquadActions";
import TeamHeader from "./TeamHeader";
import TransferCountdown, { useNow } from "./TransferCountdown";

interface Data {
  season: Season;
  teams: Team[];
  fixtures: Fixture[];
  players: Player[];
}

type LoadState = { status: "loading" } | { status: "ready"; data: Data } | { status: "error"; message: string };
type Notice = { tone: "error" | "success"; text: string } | null;

const FIXTURE_REFRESH_MS = 10 * 60_000; // picks up rescheduled kickoffs for the countdown

/** Latest matchday with at least one finished match: the matchday whose points cards show. */
function pointsMatchday(season: Season, fixtures: Fixture[]): number | null {
  const finished = new Set(fixtures.filter((f) => f.is_finished).map((f) => f.round_id));
  if (finished.has(season.current_round_id)) return season.current_round_id;
  const played = season.rounds.filter((r) => finished.has(r.id));
  return played.length ? played[played.length - 1].id : null;
}

export default function MyTeam() {
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  // Squad drafts live only in this page: no previous-matchday baseline exists yet (initial creation),
  // and nothing is loaded from or sent to the server.
  const [draft, setDraft] = useState<DraftState>(() => initialDraft());
  const [everSaved, setEverSaved] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [addTarget, setAddTarget] = useState<SlotTarget | null>(null);
  const now = useNow();

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    Promise.all([api.season(signal), api.teams(signal), api.fixtures(signal), api.players(signal)])
      .then(([season, teams, fixtures, players]) => setState({ status: "ready", data: { season, teams, fixtures, players } }))
      .catch((err: unknown) => {
        if (!signal.aborted) setState({ status: "error", message: err instanceof Error ? err.message : "שגיאה לא ידועה" });
      });
    return () => controller.abort();
  }, [attempt]);

  useEffect(() => {
    if (state.status !== "ready") return;
    const id = window.setInterval(() => {
      api.fixtures().then(
        (fixtures) => setState((s) => (s.status === "ready" ? { status: "ready", data: { ...s.data, fixtures } } : s)),
        () => undefined, // keep the last schedule if a refresh fails
      );
    }, FIXTURE_REFRESH_MS);
    return () => window.clearInterval(id);
  }, [state.status]);

  useEffect(() => {
    if (!notice) return;
    const id = window.setTimeout(() => setNotice(null), 5000);
    return () => window.clearTimeout(id);
  }, [notice]);

  const closeDetails = useCallback(() => setSelectedId(null), []);
  const closeAdd = useCallback(() => setAddTarget(null), []);

  const data = state.status === "ready" ? state.data : null;
  const playersById = useMemo(() => new Map((data?.players ?? []).map((p) => [p.id, p])), [data]);
  const clubs = useMemo(() => new Map((data?.teams ?? []).map((t) => [t.id, t])), [data]);
  const rules = useMemo(() => (data ? rulesFromSeason(data.season) : null), [data]);
  const teamName = useCallback((id: number | null) => (id === null ? "—" : clubs.get(id)?.name ?? "—"), [clubs]);
  const schedules = useMemo(() => (data ? matchdaySchedules(data.season.rounds, data.fixtures) : []), [data]);
  const shownRound = data ? pointsMatchday(data.season, data.fixtures) : null;
  const pointsFor = useCallback(
    (p: Player) => (p.last_round && p.last_round.round_id === shownRound ? p.last_round.official_points : null),
    [shownRound],
  );
  // Until the clock is known on the client, editing stays disabled (no hydration mismatch, no early edits).
  const lockReason = now === null ? "טוען את מצב חלון ההעברות…" : knownLockReason(transferWindowState(schedules, now));
  const locked = lockReason !== null;

  const apply = useCallback(
    (result: EditResult, success?: string) => {
      if (!result.ok) {
        setNotice({ tone: "error", text: result.error });
        return false;
      }
      setDraft((d) => edit(d, result.squad));
      if (success) setNotice({ tone: "success", text: success });
      return true;
    },
    [],
  );

  if (state.status === "error") {
    return (
      <div className="mx-auto mt-10 max-w-md sheet p-6 text-center">
        <Icon name="alert" className="mx-auto h-8 w-8 text-foul" />
        <p className="display mt-3 text-4xl">לא ניתן לטעון את הנתונים</p>
        <p className="mt-2 text-sm text-ink-300">{state.message}</p>
        <button type="button" onClick={() => { setState({ status: "loading" }); setAttempt((n) => n + 1); }} className="btn btn-primary mt-5">
          נסה שוב
        </button>
      </div>
    );
  }
  if (state.status === "loading" || !rules) {
    return (
      <div className="mx-auto max-w-4xl space-y-4" aria-busy="true">
        <div className="skeleton h-16 w-64" />
        <div className="skeleton h-24" />
        <div className="skeleton h-28" />
        <div className="pitch h-[30rem] opacity-60" />
        <p className="text-center text-sm text-ink-300">טוען את נתוני הקבוצה…</p>
      </div>
    );
  }

  const { season, teams, players } = state.data;
  const squad = draft.working;
  const current = season.rounds.find((r) => r.id === season.current_round_id) ?? null;
  const squadIds = squadPlayerIds(squad);
  const validation = validateSquad(squad, playersById, rules);
  const transfers = transferSummary(draft, rules);
  const blockers = saveBlockers(draft, playersById, rules);
  const dirty = isDirty(draft);
  const selected = selectedId === null ? undefined : playersById.get(selectedId);
  const name = (id: number) => shortName(playersById.get(id)?.name ?? null);

  const guard = () => {
    if (locked) setNotice({ tone: "error", text: lockReason! });
    return !locked;
  };

  const onSelectForSlot = (player: Player): string | null => {
    if (!addTarget || !guard()) return lockReason;
    const result = addPlayer(squad, addTarget, player, playersById, rules);
    if (!result.ok) return result.error;
    apply(result, `${shortName(player.name)} נוסף ${addTarget.kind === "starter" ? "להרכב הפותח" : "לספסל"}.`);
    setAddTarget(null);
    return null;
  };

  const onRemove = (id: number) => {
    if (!guard()) return;
    setDraft((d) => edit(d, removePlayer(d.working, id)));
    setNotice({ tone: "success", text: `${name(id)} הוסר מהקבוצה.` });
    if (selectedId === id) setSelectedId(null);
  };

  const onAction = (action: SquadAction) => {
    if (!guard()) return;
    switch (action.kind) {
      case "captain":
      case "vice":
        apply(setCaptain(squad, action.playerId, action.kind), `${name(action.playerId)} מונה ל${action.kind === "captain" ? "קפטן" : "סגן קפטן"}.`);
        break;
      case "toBench":
        apply(moveToBench(squad, action.playerId, playersById), `${name(action.playerId)} הועבר לספסל.`);
        break;
      case "toStarters":
        apply(moveToStarters(squad, action.playerId, playersById, rules), `${name(action.playerId)} עלה להרכב הפותח.`);
        break;
      case "swap":
        apply(swapWithStarter(squad, action.benchId, action.starterId), `${name(action.benchId)} הוחלף עם ${name(action.starterId)}.`);
        break;
      case "remove":
        onRemove(action.playerId);
        break;
    }
  };

  const onSave = () => {
    const result = saveDraft(draft, playersById, rules);
    if (!result.ok) {
      setNotice({ tone: "error", text: result.issues[0] });
      return;
    }
    setDraft(result.state);
    setEverSaved(true);
    setNotice({ tone: "success", text: "הקבוצה נשמרה מקומית בדף זה (לא נשלחה לשרת)." });
  };

  const onCancel = () => {
    setDraft(cancelDraft(draft));
    setNotice({ tone: "success", text: "השינויים שלא נשמרו בוטלו." });
  };

  return (
    <div className="grid gap-6">
      <div className="mx-auto w-full max-w-4xl space-y-4">
        <TeamHeader
          matchdayIndex={current?.index ?? null}
          totalMatchdays={season.total_rounds}
          remainingBudget={validation.remaining}
          squadCost={validation.cost}
          matchdayPoints={null}
          totalPoints={null}
          transfers={
            transfers.mode === "initial"
              ? { value: "יצירה", hint: "בניית קבוצה ראשונית: אינה נספרת כהעברות" }
              : { value: `${transfers.count}${transfers.allowed !== null ? `/${transfers.allowed}` : ""}`, hint: transfers.exceeded ? "חריגה מהמותר למחזור" : "מול הקבוצה של המחזור הקודם" }
          }
        />
        <TransferCountdown schedules={schedules} />
        {lockReason && now !== null ? (
          <p className="notice notice-error">
            <Icon name="lock" className="mt-0.5 h-5 w-5 text-foul" />
            <span>{lockReason} אפשר לצפות בקבוצה, אך לא לערוך אותה.</span>
          </p>
        ) : null}
        {notice && (
          <p
            role={notice.tone === "error" ? "alert" : "status"}
            className={`notice anim-sheet fixed inset-x-3 top-16 z-40 mx-auto max-w-md bg-ink-900 font-semibold shadow-[0_12px_32px_-12px_rgba(0,0,0,0.9)] lg:top-20 ${notice.tone === "error" ? "notice-error" : "notice-ok"}`}
          >
            <Icon name={notice.tone === "error" ? "alert" : "check"} className={`mt-0.5 h-5 w-5 ${notice.tone === "error" ? "text-foul" : "text-pass"}`} />
            {notice.text}
          </p>
        )}
        <div className="flex items-baseline justify-between gap-3 pt-2">
          <h2 className="flex items-baseline gap-3">
            <span className="text-xl font-extrabold">הרכב פותח</span>
            {validation.formation && (
              <span className="text-sm text-ink-300">
                מערך <span className="num font-bold text-snow">{validation.formation}</span>
              </span>
            )}
          </h2>
          <span className="text-sm text-ink-300">
            <span className="num font-bold text-snow">{squadIds.length}/15</span> שחקנים
          </span>
        </div>
        {/* Pitch and dugout are one object: full-bleed on phones, a single rounded surface from sm up. */}
        <div className="-mx-3 overflow-hidden sm:mx-0 sm:rounded-lg">
          <Pitch squad={squad} rules={rules} players={playersById} clubs={clubs} pointsFor={pointsFor} editable={!locked} onSelectPlayer={setSelectedId} onRemovePlayer={onRemove} onAddSlot={setAddTarget} />
          <Bench squad={squad} players={playersById} clubs={clubs} pointsFor={pointsFor} editable={!locked} onSelectPlayer={setSelectedId} onRemovePlayer={onRemove} onAddSlot={setAddTarget} />
        </div>
        {now !== null && !locked && (
          <p className="flex items-start gap-2 text-xs leading-relaxed text-ink-300">
            <Icon name="info" className="mt-px h-4 w-4 text-ink-400" />
            <span>
              {squadIds.length === 0 && <>לחצו על „+” במגרש כדי להוסיף שחקן להרכב, או בספסל כדי להוסיף מחליף. </>}
              עריכה מקומית: חלון ההעברות הרשמי ייאכף בשרת בשלב הבא, ושינויים כאן אינם הגשה רשמית.
            </span>
          </p>
        )}
        <EditControls issues={blockers} dirty={dirty} everSaved={everSaved} locked={locked} onSave={onSave} onCancel={onCancel} />
      </div>

      {selectedId !== null && (
        <Modal label="פרטי שחקן" onClose={closeDetails}>
          <PlayerDetails
            playerId={selectedId}
            fallback={selected}
            teamName={teamName}
            clubs={clubs}
            actions={selected && <SquadActions squad={squad} player={selected} players={playersById} locked={locked} onAction={onAction} />}
          />
        </Modal>
      )}

      {addTarget && (
        <AddPlayersPanel
          target={addTarget}
          players={players}
          teams={teams}
          clubs={clubs}
          teamName={teamName}
          squadIds={new Set(squadIds)}
          onSelect={onSelectForSlot}
          onClose={closeAdd}
        />
      )}
    </div>
  );
}
