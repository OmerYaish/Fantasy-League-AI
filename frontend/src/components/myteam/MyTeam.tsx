"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useAuth } from "@/components/auth/AuthProvider";
import LeagueInvitationBanner from "@/components/leagues/LeagueInvitationBanner";
import AddPlayersPanel from "@/components/players/AddPlayersPanel";
import Icon from "@/components/ui/Icon";
import Modal from "@/components/ui/Modal";
import PlayerDetails from "@/components/players/PlayerDetails";
import { api, teamApi, TeamApiError, type SavedTeamDto, type TransfersDto } from "@/lib/api";
import { loginPageHref } from "@/lib/auth";
import { edit, initialDraft, isDirty, saveBlockers, transferSummary, type DraftState } from "@/lib/draft";
import { shortName } from "@/lib/format";
import { savedTeamName, teamNameError } from "@/lib/teamName";
import { headerFigures, rowHint, seasonHint, seasonTotalView, type MatchdayResultDto, type MatchdayStatusDto } from "@/lib/matchdayResults";
import { cardPoints, draftIsShownSquad, effectiveCaptainId, pitchRoundId, pitchSwitchAtMs, roundsToLoad } from "@/lib/pitchPoints";
import { rulesFromSeason, type SlotTarget } from "@/lib/lineup";
import { addPlayer, isSelectable, moveToBench, moveToStarters, removePlayer, setCaptain, squadPlayerIds, swapWithStarter, validateSquad, type EditResult } from "@/lib/squad";
import { lockReason as windowLockReason, nextRefreshMs, windowState, type SquadWindowDto } from "@/lib/transferWindow";
import {
  adoptGuestDraft,
  baselineOf,
  browserSessionStorage,
  clearGuestDraft,
  confirmSave,
  hydrate,
  readGuestDraft,
  revert,
  storeGuestDraft,
  takeServerVersion,
  toDto,
} from "@/lib/teamSync";
import type { Fixture, Player, Season, Team } from "@/lib/types";

import Bench from "./Bench";
import EditControls, { type SaveMode } from "./EditControls";
import Pitch from "./Pitch";
import SquadActions, { type SquadAction } from "./SquadActions";
import TeamHeader from "./TeamHeader";
import TeamNameInput from "./TeamNameInput";
import TransferCountdown, { useNow } from "./TransferCountdown";
import { useRoundPoints } from "./useRoundPoints";

interface Data {
  season: Season;
  teams: Team[];
  fixtures: Fixture[];
  players: Player[];
}

type LoadState = { status: "loading" } | { status: "ready"; data: Data } | { status: "error"; message: string };
type Notice = { tone: "error" | "success"; text: string } | null;
/** Result of loading the signed-in user's saved team, for one user and attempt (`key`); loading until set. */
type TeamLoad = { key: string; status: "ready" } | { key: string; status: "error"; message: string } | null;

const FIXTURE_REFRESH_MS = 10 * 60_000; // picks up rescheduled kickoffs and newly captured or corrected points

/** Latest matchday with at least one finished match: the cards' matchday only when the server's window is unknown. */
function pointsMatchday(season: Season, fixtures: Fixture[]): number | null {
  const finished = new Set(fixtures.filter((f) => f.is_finished).map((f) => f.round_id));
  if (finished.has(season.current_round_id)) return season.current_round_id;
  const played = season.rounds.filter((r) => finished.has(r.id));
  return played.length ? played[played.length - 1].id : null;
}

/** The header's results request: no figure is shown until it is ready, and none is invented on error. */
type ResultsState = { status: "loading" } | { status: "error" } | { status: "ready"; results: MatchdayResultDto[]; matchdays: MatchdayStatusDto[] | null };

export default function MyTeam() {
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const { state: auth, refresh: refreshAuth } = useAuth();
  // baseline = the user's last locked squad from the server (null in initial creation); saved = the last
  // squad the server confirmed for this user; working = the draft being edited (see lib/teamSync.ts).
  // A guest draft kept in this tab (e.g. from before signing in) is picked up on the first client render.
  const [draft, setDraft] = useState<DraftState>(() => {
    const guest = readGuestDraft(browserSessionStorage());
    return guest ? { ...initialDraft(), working: guest } : initialDraft();
  });
  const [version, setVersion] = useState<number | null>(null); // null: no team saved on the server yet
  const [serverTransfers, setServerTransfers] = useState<TransfersDto | null>(null); // the server's transfer status
  const [teamLoad, setTeamLoad] = useState<TeamLoad>(null);
  const [teamAttempt, setTeamAttempt] = useState(0);
  const [seenUser, setSeenUser] = useState<string | null | undefined>(undefined);
  const [keepDraftOnSignOut, setKeepDraftOnSignOut] = useState(false);
  const [saving, setSaving] = useState(false);
  const [naming, setNaming] = useState(false);
  const [names, setNames] = useState<{ owner: string | null; saved: string | null; draft: string }>({
    owner: null, saved: null, draft: "",
  });
  const [conflict, setConflict] = useState<{ current: SavedTeamDto | null } | null>(null);
  const [windowDto, setWindowDto] = useState<SquadWindowDto | null | undefined>(undefined); // undefined: loading
  const [windowAttempt, setWindowAttempt] = useState(0);
  const [notice, setNotice] = useState<Notice>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [addTarget, setAddTarget] = useState<SlotTarget | null>(null);
  // Also ticks exactly at the open window's closing time, so the cards switch matchday at the lock itself.
  const now = useNow(30_000, pitchSwitchAtMs(windowDto));
  const [pointsRefresh, setPointsRefresh] = useState(0);
  const mode: SaveMode | null = auth.status === "loading" ? null : auth.status === "authenticated" ? "member" : "guest";
  const userId = auth.status === "authenticated" ? auth.user.id : null;
  const writes = useRef<{ owner: string | null; controller: AbortController } | null>(null);
  useEffect(() => {
    const scope = { owner: userId, controller: new AbortController() };
    writes.current = scope;
    return () => scope.controller.abort();
  }, [userId]);

  // Signing out (from the menu) starts an empty guest draft, so the account's squad is not left in the
  // page; a session that expired during a save keeps the draft so it can be saved after signing in again.
  if (mode !== null && seenUser !== userId) {
    setSeenUser(userId);
    setNames({ owner: userId, saved: null, draft: "" });
    setNaming(false);
    setSaving(false);
    if (typeof seenUser === "string" && userId === null) {
      if (!keepDraftOnSignOut) setDraft(initialDraft());
      else setDraft((d) => ({ ...d, baseline: null })); // a guest has no locked squad
      setKeepDraftOnSignOut(false);
      setVersion(null);
      setServerTransfers(null);
      setConflict(null);
    }
  }

  // The running player-pool request, so the saved team can be requested alongside it instead of after it.
  const poolRequest = useRef<Promise<Player[]> | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const pool = api.squadPlayers(signal);
    poolRequest.current = pool;
    Promise.all([api.season(signal), api.teams(signal), api.fixtures(signal), pool])
      .then(([season, teams, fixtures, players]) => setState({ status: "ready", data: { season, teams, fixtures, players } }))
      .catch((err: unknown) => {
        if (!signal.aborted) setState({ status: "error", message: err instanceof Error ? err.message : "שגיאה לא ידועה" });
      });
    return () => controller.abort();
  }, [attempt]);

  useEffect(() => {
    if (state.status !== "ready") return;
    const id = window.setInterval(() => {
      setPointsRefresh((n) => n + 1); // same cadence: picks up points captured after each evening's matches
      api.fixtures().then(
        (fixtures) => setState((s) => (s.status === "ready" ? { status: "ready", data: { ...s.data, fixtures } } : s)),
        () => undefined, // keep the last schedule if a refresh fails
      );
    }, FIXTURE_REFRESH_MS);
    return () => window.clearInterval(id);
  }, [state.status]);

  // The server's squad-editing window, refreshed at its next transition (or every minute).
  useEffect(() => {
    const controller = new AbortController();
    teamApi.window(controller.signal).then(
      (res) => setWindowDto(res.window),
      () => {
        if (!controller.signal.aborted) setWindowDto(null); // unknown: editing fails closed
      },
    );
    return () => controller.abort();
  }, [windowAttempt]);

  useEffect(() => {
    if (windowDto === undefined) return;
    const at = Date.now();
    const id = window.setTimeout(() => setWindowAttempt((n) => n + 1), nextRefreshMs(windowState(windowDto, at), at));
    return () => window.clearTimeout(id);
  }, [windowDto]);

  // Signed in: load the saved team as soon as the user is known, and place it once the player pool is known too;
  // a guest draft from before sign-in is offered on top of it as unsaved changes (never saved without the user's
  // click). `attempt` is part of the key: retrying a failed page load starts a new pool request.
  const teamKey = userId === null ? null : `${userId}#${teamAttempt}#${attempt}`;
  const teamStatus = teamKey === null ? "idle" : teamLoad?.key === teamKey ? teamLoad.status : "loading";
  useEffect(() => {
    const poolLoad = poolRequest.current;
    if (teamKey === null || poolLoad === null) return;
    const storage = browserSessionStorage();
    const controller = new AbortController();
    teamApi.load(controller.signal).then(
      async (res) => {
        const pool = await poolLoad.catch(() => null);
        // Without the pool nothing is placed (or reported as removed): the page shows the data error and its retry.
        if (controller.signal.aborted || pool === null) return;
        const synced = adoptGuestDraft(hydrate(res.team, new Map(pool.map((p) => [p.id, p])), res.transfers), readGuestDraft(storage));
        clearGuestDraft(storage);
        setDraft(synced.draft);
        setVersion(synced.version);
        setNames({ owner: userId, saved: savedTeamName(res.team?.name), draft: "" });
        setServerTransfers(res.transfers ?? null);
        setConflict(null);
        setWindowDto(res.window);
        setTeamLoad({ key: teamKey, status: "ready" });
        if (synced.adopted) setNotice({ tone: "success", text: "הטיוטה שבניתם כאורחים שוחזרה. שמרו כדי לשייך אותה לחשבון." });
        else if (synced.removedIds.length) {
          setNotice({ tone: "error", text: `${synced.removedIds.length} שחקנים מהקבוצה השמורה אינם זמינים עוד והוסרו מהטיוטה. השלימו את הקבוצה ושמרו.` });
        } else if (res.selection && !res.selection.available) {
          setNotice({ tone: "error", text: "רשימת השחקנים הזמינים לבחירה אינה זמינה כרגע. אפשר לשנות הרכב וקפטן, אך הוספת שחקנים חדשים חסומה." });
        } else if (res.team?.unselectable_player_ids?.length) {
          setNotice({ tone: "error", text: `${res.team.unselectable_player_ids.length} שחקנים בקבוצה השמורה אינם זמינים עוד לבחירה בספורט5. הם נשארים בקבוצה, אך לא ניתן לבחור בהם מחדש לאחר הסרה.` });
        }
      },
      (err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof TeamApiError && err.kind === "unauthenticated") {
          setKeepDraftOnSignOut(true); // keep any draft: the page continues as a guest
          void refreshAuth();
          return;
        }
        setTeamLoad({ key: teamKey, status: "error", message: err instanceof Error ? err.message : "שגיאה לא ידועה" });
      },
    );
    return () => controller.abort();
  }, [teamKey, refreshAuth, userId]);

  // Signed in: the user's own stored matchday results, read only for the header's two scoring figures.
  const [resultsLoad, setResultsLoad] = useState<{ key: string; state: ResultsState } | null>(null);
  const resultsKey = userId === null ? null : String(userId);
  const resultsState: ResultsState | null =
    resultsKey === null ? null : resultsLoad?.key === resultsKey ? resultsLoad.state : { status: "loading" };
  useEffect(() => {
    if (resultsKey === null) return;
    const controller = new AbortController();
    teamApi.results(controller.signal).then(
      (res) => setResultsLoad({ key: resultsKey, state: { status: "ready", results: res.results, matchdays: res.matchdays ?? null } }),
      () => {
        if (!controller.signal.aborted) setResultsLoad({ key: resultsKey, state: { status: "error" } });
      },
    );
    return () => controller.abort();
  }, [resultsKey]);

  // Guests: keep the draft in this tab so signing in (a round trip through Google) does not lose it.
  useEffect(() => {
    if (mode === "guest") storeGuestDraft(browserSessionStorage(), draft.working);
  }, [mode, draft.working]);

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
  // The transfer allowance is the server's (Sport5's per-matchday value, or unlimited in a verified stage
  // transition); the client never assumes its own.
  const stageTransition = serverTransfers?.mode === "stage_transition";
  const allowance = serverTransfers?.free_per_matchday ?? null;
  const rules = useMemo(() => {
    if (!data) return null;
    const base = rulesFromSeason(data.season);
    if (stageTransition) return { ...base, transfersPerMatchday: null };
    return allowance === null ? base : { ...base, transfersPerMatchday: allowance };
  }, [data, allowance, stageTransition]);
  const teamName = useCallback((id: number | null) => (id === null ? "—" : clubs.get(id)?.name ?? "—"), [clubs]);
  // The cards' matchday follows the server's window (lib/pitchPoints.ts): the last locked matchday until the
  // next lock, then the newly locked one at that instant. Points come from one request per matchday.
  const shownRound = data && now !== null ? pitchRoundId(windowDto, now, pointsMatchday(data.season, data.fixtures)) : null;
  const roundPoints = useRoundPoints(roundsToLoad(windowDto, shownRound), squadPlayerIds(draft.working), pointsRefresh);
  const shownPoints = roundPoints(shownRound);
  // The captain's card shows his doubled contribution; who is doubled is team scoring's decision.
  const storedResults = resultsState?.status === "ready" ? resultsState.results : null;
  const doubled = effectiveCaptainId(shownPoints, shownRound, storedResults, {
    captainId: draft.working.captainId,
    viceCaptainId: draft.working.viceCaptainId,
    isShownSquad: now !== null && draftIsShownSquad(windowDto, now),
  });
  const pointsFor = useCallback((p: Player) => cardPoints(shownPoints, p.id, doubled), [shownPoints, doubled]);
  // Until the clock and the server's window are known, editing stays disabled (fail closed).
  const windowView = windowDto === undefined || now === null ? ({ kind: "loading" } as const) : windowState(windowDto, now);
  const lockReason = windowLockReason(windowView);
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

  if (teamStatus === "error" && teamLoad?.status === "error") {
    return (
      <div className="mx-auto mt-10 max-w-md sheet p-6 text-center">
        <Icon name="alert" className="mx-auto h-8 w-8 text-foul" />
        <p className="display mt-3 text-4xl">לא ניתן לטעון את הקבוצה השמורה</p>
        <p className="mt-2 text-sm text-ink-300">{teamLoad.message}</p>
        <button type="button" onClick={() => setTeamAttempt((n) => n + 1)} className="btn btn-primary mt-5">
          נסה שוב
        </button>
      </div>
    );
  }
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
  if (state.status === "loading" || !rules || mode === null || (mode === "member" && teamStatus !== "ready")) {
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
  const selectablePlayers = players.filter(isSelectable);
  const squad = draft.working;
  const current = season.rounds.find((r) => r.id === season.current_round_id) ?? null;
  const squadIds = squadPlayerIds(squad);
  const validation = validateSquad(squad, playersById, rules);
  const transfers = transferSummary(draft, rules);
  const nameIssue = mode === "member" && version === null ? teamNameError(names.draft) : null;
  const blockers = [...saveBlockers(draft, playersById, rules), ...(nameIssue ? [nameIssue] : [])];
  const dirty = isDirty(draft);
  const selected = selectedId === null ? undefined : playersById.get(selectedId);
  const name = (id: number) => shortName(playersById.get(id)?.name ?? null);
  const results = resultsState?.status === "ready" ? headerFigures(resultsState.results, resultsState.matchdays) : null;
  const seasonFigure = results ? seasonTotalView(results.season) : null;
  const matchdayHint =
    results?.latest
      ? rowHint(results.latest)
      : mode === "member" && version !== null
        ? resultsState?.status === "ready"
          ? "טרם חושב ניקוד"
          : resultsState?.status === "error"
            ? "לא ניתן לטעון את הניקוד"
            : undefined
        : "אין קבוצה שמורה";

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

  const onSave = async () => {
    if (mode !== "member" || saving || naming) return;
    const scope = writes.current;
    if (!scope || scope.owner !== userId || scope.controller.signal.aborted) return;
    if (blockers.length) {
      setNotice({ tone: "error", text: blockers[0] });
      return;
    }
    if (!guard()) return;
    const sent = draft.working;
    setSaving(true);
    try {
      const res = await teamApi.save(version === null
        ? { squad: toDto(sent), expected_version: null, name: names.draft.trim() }
        : { squad: toDto(sent), expected_version: version }, fetch, scope.controller.signal);
      if (scope.controller.signal.aborted) return;
      if (!res.team) throw new TeamApiError("server", "אירעה שגיאה בשמירה.", null);
      const synced = confirmSave(draft, res.team, res.transfers);
      // Edits made while the request was in flight stay as unsaved changes on top of the confirmed squad.
      setDraft((d) => ({ ...synced.draft, working: d.working === sent ? synced.draft.working : d.working }));
      setVersion(synced.version);
      setNames((previous) => previous.owner === userId
        ? { owner: userId, saved: savedTeamName(res.team?.name), draft: "" } : previous);
      setServerTransfers(res.transfers ?? null);
      setConflict(null);
      setWindowDto(res.window);
      setNotice({ tone: "success", text: "הקבוצה נשמרה בחשבון שלך." });
    } catch (err) {
      if (scope.controller.signal.aborted) return;
      const e = err instanceof TeamApiError ? err : new TeamApiError("server", "אירעה שגיאה בשמירה.", null);
      if (e.kind === "unauthenticated") {
        setKeepDraftOnSignOut(true); // the draft survives the expired session
        void refreshAuth();
      } else if (e.kind === "conflict") {
        setConflict({ current: e.details.current ?? null });
      } else if (e.kind === "locked" && e.details.window) {
        setWindowDto(e.details.window);
      } else if (e.details.code === "transfer_limit_exceeded" && e.details.transfers) {
        setDraft((d) => ({ ...d, baseline: baselineOf(e.details.transfers) ?? d.baseline })); // the server's baseline wins
      }
      setNotice({ tone: "error", text: e.kind === "invalid" && e.details.issues?.length ? e.details.issues[0].message : e.message });
    } finally {
      if (!scope.controller.signal.aborted) setSaving(false);
    }
  };

  const onSaveName = async () => {
    if (mode !== "member" || naming || saving || teamNameError(names.draft)) return;
    const scope = writes.current;
    if (!scope || scope.owner !== userId || scope.controller.signal.aborted) return;
    setNaming(true);
    try {
      const res = await teamApi.setName(names.draft.trim(), fetch, scope.controller.signal);
      if (scope.controller.signal.aborted) return;
      setNames((previous) => previous.owner === userId ? { ...previous, saved: res.name, draft: "" } : previous);
      setNotice({ tone: "success", text: "שם הקבוצה נשמר. ההרכב והניקוד לא השתנו." });
    } catch (err) {
      if (scope.controller.signal.aborted) return;
      const e = err instanceof TeamApiError ? err : new TeamApiError("server", "לא ניתן לשמור את שם הקבוצה. נסו שוב.", null);
      if (e.kind === "unauthenticated") void refreshAuth();
      if (e.details.code === "team_name_locked" && e.details.current) {
        const currentName = savedTeamName(e.details.current.name);
        setNames((previous) => previous.owner === userId ? { ...previous, saved: currentName } : previous);
      }
      setNotice({ tone: "error", text: e.message });
    } finally {
      if (!scope.controller.signal.aborted) setNaming(false);
    }
  };

  const onCancel = () => {
    setDraft(revert(draft));
    setNotice({ tone: "success", text: mode === "member" ? "השינויים בוטלו: מוצגת הגרסה השמורה בחשבון." : "השינויים שלא נשמרו בוטלו." });
  };

  const onTakeServerVersion = () => {
    if (!conflict) return;
    const synced = takeServerVersion(draft, conflict.current, playersById);
    setDraft(synced.draft);
    setVersion(synced.version);
    setNames((previous) => ({ ...previous, saved: savedTeamName(conflict.current?.name) }));
    setConflict(null);
    setNotice({ tone: "success", text: "נטענה הגרסה השמורה העדכנית." });
  };

  return (
    <div className="grid gap-6">
      <div className="mx-auto w-full max-w-4xl space-y-4">
        <LeagueInvitationBanner saved={mode === "member" && teamStatus === "ready" && version !== null} />
        <TeamHeader
          name={names.owner === userId ? names.saved : null}
          matchdayIndex={current?.index ?? null}
          totalMatchdays={season.total_rounds}
          remainingBudget={validation.remaining}
          squadCost={validation.cost}
          matchdayPoints={results?.matchdayPoints ?? null}
          matchdayHint={matchdayHint}
          totalPoints={seasonFigure?.value ?? null}
          totalNote={seasonFigure?.note ?? undefined}
          totalHint={seasonHint(results?.season)}
          transfers={
            transfers.mode === "transfers"
              ? {
                  value: `${transfers.count}${transfers.allowed !== null ? `/${transfers.allowed}` : ""}`,
                  hint: transfers.exceeded
                    ? "חריגה מהמותר למחזור"
                    : stageTransition
                      ? "מעבר שלב: העברות ללא הגבלה"
                      : serverTransfers?.rules_unavailable
                        ? "לא ניתן לאמת כרגע את מכסת ההעברות"
                        : serverTransfers?.stage_verified === false
                          ? "כללי המעבר לשלב הבא טרם אומתו מול ספורט 5"
                        : serverTransfers?.baseline?.round_index
                      ? `מול הקבוצה שננעלה במחזור ${serverTransfers.baseline.round_index}`
                      : "מול הקבוצה שננעלה במחזור הקודם",
                }
              : { value: "יצירה", hint: "בניית קבוצה — העברות ללא הגבלה" }
          }
        />
        {mode === "member" && !names.saved && (
          <TeamNameInput
            value={names.draft} busy={saving || naming}
            onChange={(value) => setNames((previous) => ({ ...previous, draft: value }))}
            onSave={version !== null ? () => void onSaveName() : undefined}
          />
        )}
        <TransferCountdown state={windowView} now={now} />
        {mode === "guest" && (
          <p className="notice notice-warn">
            <Icon name="info" className="mt-0.5 h-5 w-5 text-amber" />
            <span>
              אתם גולשים כאורחים: אפשר לבנות קבוצה, אך היא אינה נשמרת לצמיתות.{" "}
              <a href={loginPageHref("/")} className="font-bold underline underline-offset-2">
                התחברו עם Google
              </a>{" "}
              כדי לשמור אותה בחשבון.
            </span>
          </p>
        )}
        {conflict && (
          <div className="notice notice-error" role="alert">
            <Icon name="alert" className="mt-0.5 h-5 w-5 text-foul" />
            <div className="space-y-2">
              <p>הקבוצה עודכנה בינתיים בחלון או במכשיר אחר, ולכן השמירה לא בוצעה. השינויים שלכם עדיין כאן.</p>
              <button type="button" onClick={onTakeServerVersion} className="btn btn-ghost">
                טענו את הגרסה השמורה (השינויים שלכם יבוטלו)
              </button>
            </div>
          </div>
        )}
        {lockReason && windowView.kind !== "loading" ? (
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
              {mode === "member"
                ? transfers.mode === "transfers"
                  ? "השינויים נשמרים בשרת רק בלחיצה על „שמירה”. ההעברות נספרות מול הקבוצה שננעלה במחזור הקודם; החזרת שחקן ממנה מחזירה את ההעברה."
                  : `השינויים נשמרים בשרת רק בלחיצה על „שמירה”. עד הנעילה הראשונה של הקבוצה אין הגבלת העברות${allowance !== null ? `; ממנה ואילך יש ${allowance} העברות לכל מחזור` : ""}.`
                : "הטיוטה נשמרת בלשונית זו בלבד עד שתתחברו."}
            </span>
          </p>
        )}
        <EditControls
          mode={mode}
          issues={blockers}
          dirty={dirty}
          hasSavedTeam={version !== null}
          saving={saving || naming}
          locked={locked}
          signInHref={loginPageHref("/")}
          onSave={() => void onSave()}
          onCancel={onCancel}
        />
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
          squad={squad}
          players={selectablePlayers}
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
