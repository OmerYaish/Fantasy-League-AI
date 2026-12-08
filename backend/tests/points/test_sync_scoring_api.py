"""Official points sync, matchday scoring and the read-only APIs on an in-memory MongoDB (Step 17E.2).

Sport5 is a fake client (tests/points/sport5_fakes.py); the squads come from the four-matchday test season of
tests/teams (rounds 801-804, matchday i+1 locks at lock(i)).
"""
import asyncio
import contextlib
import io
import json
from datetime import UTC, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from pymongo.errors import OperationFailure

from app import cli
from app.ingestion.client import Sport5UnavailableError
from app.repositories.scoring import MatchdayResultsStore, OfficialPointsStore
from app.repositories.teams import TeamStore
from app.services.matchday_scoring import RoundNotLocked, score_round
from app.services.official_points import OfficialRecord
from app.services.official_points_sync import RoundNotPlayable, sync_round_points
from tests.points.sport5_fakes import FakeSport5, detail, game, league, played, raw_player, sheet, teams, total, unused
from tests.teams.data import SEASON_ID, squad
from tests.teams.test_round_entries import R1, R2, R3, EntryTestCase, FakeClient, between, lock, three_transfers

IL = ZoneInfo("Asia/Jerusalem")
SQUAD_POS = {1: "GK", 2: "GK", 3: "GK", 10: "DEF", 11: "DEF", 12: "DEF", 13: "DEF", 14: "DEF", 15: "DEF", 16: "DEF",
             20: "MID", 21: "MID", 22: "MID", 23: "MID", 24: "MID", 26: "MID", 27: "MID", 30: "FWD", 31: "FWD", 32: "FWD", 33: "FWD"}
TEAM = {pid: 1 + pid % 9 for pid in SQUAD_POS}  # synthetic club ids 1-9


def nonempty(snapshot):
    return {name: docs for name, docs in snapshot.items() if docs}


def run(coro):
    return asyncio.run(coro)


def round_games(rid, start, started=None, bench=()):
    """Five matches between clubs 1-10. With `started`, every match has a full Sport5 match sheet: those players
    (and one filler per club) started, `bench` sat unused on the bench; everyone else was in no matchday squad."""
    def club(team):
        return ([pid for pid in started if TEAM.get(pid) == team] + [900 + team],
                [pid for pid in bench if TEAM.get(pid) == team])
    out = []
    for i in range(5):
        a, b = 2 * i + 1, 2 * i + 2
        comp = None
        if started is not None:
            (a_play, a_bench), (b_play, b_bench) = club(a), club(b)
            comp = sheet(a_play, b_play, a_bench, b_bench)
        out.append(game(rid * 10 + i, rid, a, b, start + timedelta(hours=i % 2), composition=comp))
    return out


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class SyncTest(EntryTestCase):
    """Round 801 kicked off 16 Sep 19:45; its last match ends 16 Sep 22:35, so points are final from 17 Sep 16:00."""

    def setUp(self):
        super().setUp()
        self.start = datetime(2026, 9, 16, 19, 45)
        self.games = round_games(R1, self.start) + round_games(R2, self.start + timedelta(days=14))
        self.clock = Clock(datetime(2026, 9, 17, 10, 0, tzinfo=IL))  # before 16:00: provisional
        self.store = OfficialPointsStore(self.db)
        run(self.store.ensure_indexes())
        self.sleeps = []

    def fake(self, rows, details=None):
        return FakeSport5(league(SEASON_ID, self.games, [R1, R2]), teams(rows), details or {})

    def bulk_rows(self, **special):
        """Everyone in the pool played round 801 and scored 2, unless given: pid -> lastRound tuple or None."""
        rows = []
        for pid, pos in SQUAD_POS.items():
            last = special.get(f"p{pid}", (R1, total(played(90)), played(90)))
            rows.append(raw_player(pid, TEAM[pid], pos, last))
        return rows

    def sync(self, client, rounds=(R1,), dry_run=False, squads=None, **kw):
        return run(sync_round_points(client, self.store, SEASON_ID, list(rounds), squad_players=squads or {},
                                     dry_run=dry_run, now=self.clock, sleep=self.sleeps.append, **kw))

    def doc(self, pid, rid=R1):
        return run(self.store.get(season_id=SEASON_ID, round_id=rid, player_id=pid))

    def test_dry_run_writes_nothing_and_counts_requests(self):
        client = self.fake(self.bulk_rows())
        before = self.db.snapshot()
        report = self.sync(client, dry_run=True)
        self.assertEqual(self.db.snapshot(), before)
        self.assertEqual(report.requests.as_dict()["requests"], {"Leagues/Get": 1, "Players/GetTeamsAndPlayers": 1})
        r = report.rounds[0].summary()
        self.assertEqual((r["players"], r["with_points"], r["changes"]), (len(SQUAD_POS), len(SQUAD_POS), {"new": len(SQUAD_POS)}))

    def test_write_stores_counts_raw_stats_and_status(self):
        brace = played(90, Goals=(2, 9), Assists=(1, 3), YellowCards=(1, -1))
        client = self.fake(self.bulk_rows(p30=(R1, total(brace), brace), p31=(R1, 0, unused())))
        self.sync(client)
        doc = self.doc(30)
        self.assertEqual((doc["points"], doc["participation"], doc["finality"], doc["revision"]), (total(brace), "played", "provisional", 1))
        self.assertEqual(doc["native_stats"]["Goals"], {"Count": 2, "Points": 9})
        self.assertEqual((doc["source"], doc["round_complete"]), ("Players/GetTeamsAndPlayers", True))
        self.assertEqual((self.doc(31)["points"], self.doc(31)["participation"]), (0, "did_not_play"))
        self.assertEqual(len(self.db["official_round_sync_runs"].docs), 1)
        self.assertEqual(self.db["player_round_stats"].docs, [])  # training data untouched
        self.assertEqual(self.db["fantasy_teams"].docs, [])

    def test_resync_is_idempotent_then_finality_upgrades_in_place(self):
        client = self.fake(self.bulk_rows())
        self.sync(client)
        self.assertEqual(self.sync(client).rounds[0].changes, {"unchanged": len(SQUAD_POS)})
        self.clock.t = datetime(2026, 9, 17, 16, 0, tzinfo=IL)
        self.assertEqual(self.sync(client).rounds[0].changes, {"status_only": len(SQUAD_POS)})
        self.assertEqual((self.doc(30)["finality"], self.doc(30)["revision"]), ("final", 1))
        self.assertEqual(self.db["official_round_point_revisions"].docs, [])

    def test_a_correction_creates_a_revision_and_archives_the_previous_values(self):
        self.sync(self.fake(self.bulk_rows()))
        fixed = played(90, Assists=(1, 3))
        self.clock.t = datetime(2026, 9, 18, 9, 0, tzinfo=IL)
        report = self.sync(self.fake(self.bulk_rows(p30=(R1, total(fixed), fixed))))
        self.assertEqual(report.rounds[0].changes["corrected"], 1)
        doc = self.doc(30)
        self.assertEqual((doc["points"], doc["revision"], doc["native_stats"]["Assists"]["Count"]), (total(fixed), 2, 1))
        [old] = run(self.store.revisions(season_id=SEASON_ID, round_id=R1, player_id=30))
        self.assertEqual((old["points"], old["revision"], old["native_stats"]["Assists"]["Count"]), (2, 1, 0))

    def test_unknown_categories_are_stored(self):
        native = played(90, Saves=(4, 1))
        self.sync(self.fake(self.bulk_rows(p1=(R1, total(native), native))))
        self.assertEqual(self.doc(1)["native_stats"]["Saves"], {"Count": 4, "Points": 1})
        report = self.sync(self.fake(self.bulk_rows(p1=(R1, total(native), native))), dry_run=True)
        self.assertEqual(report.rounds[0].summary()["unknown_stat_categories"], ["Saves"])

    def test_squad_players_get_explicit_detail_first_paced_and_capped(self):
        # No match sheets: 12 and 13 have no row for 801 (latest row earlier / none); 22 and 23: a later row.
        rows = self.bulk_rows(p12=None, p13=None, p22=(R2, 1, played(10)), p23=(R2, 1, played(10)))
        details = {12: detail(12, TEAM[12], "DEF", {}), 22: detail(22, TEAM[22], "MID", {R1: (5, played(90, Goals=(1, 5)), [(8011, True, 5)])}),
                   23: detail(23, TEAM[23], "MID", {R1: (0, unused(), [(8012, False, 0)])})}
        client = self.fake(rows, details)
        report = self.sync(client, squads={R1: {12, 22}}, max_detail_requests=2, detail_delay=1.0)
        self.assertEqual([pid for name, pid in client.calls if name == "Players/GetPlayerData"], [12, 22])  # squad first
        self.assertEqual(self.sleeps, [1.0])  # paced between detail requests
        self.assertEqual((report.detail_planned, report.detail_fetched, report.detail_skipped_cap), (4, 2, 2))
        # Sport5 has nothing for 12 in 801 and there is no sheet: no data, never "did not play".
        self.assertEqual((self.doc(12)["participation"], self.doc(12)["evidence"], self.doc(12)["completeness"]),
                         ("no_data", "no_evidence", "no_data"))
        self.assertEqual((self.doc(12)["stats_row"], self.doc(12)["source"]), ("absent", "Players/GetPlayerData"))
        self.assertEqual((self.doc(22)["points"], self.doc(22)["evidence"], self.doc(22)["completeness"]),
                         (5, "round_stats+has_played", "complete"))
        self.assertEqual((self.doc(23)["participation"], self.doc(23)["stats_row"]), ("no_data", "unknown"))  # over the cap
        self.assertEqual((self.doc(13)["participation"], self.doc(13)["stats_row"]), ("no_data", "absent"))
        self.assertEqual(report.rounds[0].squad_unresolved, [12])
        self.assertEqual(report.rounds[0].summary()["completeness"], {"complete": len(SQUAD_POS) - 3, "no_data": 3})

    def test_latest_round_with_match_sheets_needs_no_detail_requests(self):
        """Like round 289 today: the bulk rows plus the match sheets account for every player."""
        pool = set(SQUAD_POS)
        self.games = round_games(R1, self.start, started=pool - {12, 13, 23}, bench=[23]) + \
            round_games(R2, self.start + timedelta(days=14))
        rows = self.bulk_rows(p12=None, p13=(R1 - 1, 4, played(90)), p23=(R1, 0, unused()))
        client = self.fake(rows)
        report = self.sync(client, squads={R1: pool}, dry_run=True)
        self.assertEqual((client.count("Players/GetPlayerData"), report.detail_planned), (0, 0))
        records = {r.player_id: r for r in report.rounds[0].records}
        self.assertEqual((records[12].participation, records[12].evidence), ("did_not_play", "not_in_any_match_squad"))
        self.assertEqual((records[13].participation, records[13].stats_row), ("did_not_play", "absent"))
        self.assertEqual((records[23].participation, records[23].evidence, records[23].points),
                         ("did_not_play", "round_stats+match_sheet_bench_unused", 0))
        self.assertEqual((records[30].participation, records[30].evidence), ("played", "round_stats+match_sheet_started"))
        summary = report.rounds[0].summary()
        self.assertEqual((summary["completeness"], summary["squad_players_unresolved"]), ({"complete": len(pool)}, []))
        self.assertTrue(summary["round"]["sheets_complete"])

    def test_a_missing_match_sheet_blocks_the_did_not_play_inference(self):
        pool = set(SQUAD_POS)
        self.games = round_games(R1, self.start, started=pool - {12}) + round_games(R2, self.start + timedelta(days=14))
        g = next(g for g in self.games if g["roundId"] == R1 and TEAM[12] in (g["teamAId"], g["teamBId"]))
        g["resultData"] = json.dumps({"HostGoals": 1, "GuestGoals": 0, "Status": 6})  # finished, but no match sheet
        report = self.sync(self.fake(self.bulk_rows(p12=None)), dry_run=True, max_detail_requests=0)
        status = report.rounds[0].status
        self.assertFalse(status.sheets_complete)
        self.assertEqual(len(status.missing_sheet_fixture_ids), 1)
        rec = next(r for r in report.rounds[0].records if r.player_id == 12)
        self.assertEqual((rec.participation, rec.completeness), ("no_data", "no_data"))

    def test_a_player_missing_from_the_feed_is_reported_not_guessed(self):
        rows = [r for r in self.bulk_rows() if r["id"] != 21]
        report = self.sync(self.fake(rows), squads={R1: {21}}, dry_run=True, max_detail_requests=0)
        rec = next(r for r in report.rounds[0].records if r.player_id == 21)
        self.assertEqual((rec.participation, rec.evidence, rec.completeness), ("no_data", "not_in_player_feed", "no_data"))
        self.assertEqual(report.rounds[0].squad_unresolved, [21])

    def test_stored_detail_is_never_downgraded_and_final_detail_is_not_refetched(self):
        rows = self.bulk_rows(p22=(R2, 1, played(10)))
        details = {22: detail(22, TEAM[22], "MID", {R1: (5, played(90, Goals=(1, 5)), [(8011, True, 5)])})}
        self.clock.t = datetime(2026, 9, 20, 10, 0, tzinfo=IL)  # final
        self.sync(self.fake(rows, details))
        client = self.fake(rows, details)
        report = self.sync(client, max_detail_requests=0)  # cannot fetch: the bulk record says less
        self.assertEqual(report.rounds[0].changes["unchanged"] + report.rounds[0].changes["kept_stronger"], len(SQUAD_POS))
        self.assertEqual((self.doc(22)["points"], self.doc(22)["source"]), (5, "Players/GetPlayerData"))
        report = self.sync(client)
        self.assertEqual((client.count("Players/GetPlayerData"), report.detail_skipped_final), (0, 1))

    def test_timeouts_are_retried_and_failures_reported(self):
        client = self.fake(self.bulk_rows(p22=(R2, 1, played(10))), {})
        client.fail["bulk"] = [Sport5UnavailableError("timeout")]
        report = self.sync(client)
        self.assertEqual((client.count("Players/GetTeamsAndPlayers"), report.requests.retries), (2, 1))
        self.assertEqual(report.requests.failures, ["player 22: Sport5ResponseError"])  # maintenance page: no retry
        self.assertEqual(self.doc(22)["participation"], "no_data")

    def test_explicit_match_detail_enrichment_includes_past_players_and_is_capped(self):
        self.games = [game(8010, R1, 1, 2, self.start, composition=sheet([10, 999], [20]))]
        rows = [raw_player(10, 1, "DEF", (R1, 2, played())), raw_player(20, 2, "MID", (R1, 2, played()))]
        client = self.fake(rows, {999: detail(999, 1, "MID", {R1: (2, played(), [(8010, True, 2)])})})
        before = self.db.snapshot()
        report = self.sync(client, dry_run=True, include_match_details=True, max_detail_requests=1, squads={R1: {999}})
        self.assertEqual(self.db.snapshot(), before)
        self.assertEqual((report.detail_planned, report.detail_fetched, report.detail_skipped_cap), (3, 1, 2))
        self.assertIn(("Players/GetPlayerData", 999), client.calls)
        historical = next(r for r in report.rounds[0].records if r.player_id == 999)
        self.assertEqual(historical.games[0]["native_stats"]["MinutesPlayed"]["Count"], 90)

    def test_retained_detail_is_counted_in_dry_run_coverage(self):
        self.clock.t = datetime(2026, 9, 20, 10, 0, tzinfo=IL)
        rows = self.bulk_rows(p22=(R2, 1, played(10)))
        details = {22: detail(22, TEAM[22], "MID", {R1: (5, played(), [(8011, True, 5)])})}
        self.sync(self.fake(rows, details))
        report = self.sync(self.fake(rows, details), dry_run=True, max_detail_requests=0)
        self.assertEqual(report.rounds[0].summary()["completeness"], {"complete": len(SQUAD_POS)})
        self.assertEqual(report.rounds[0].summary()["with_points"], len(SQUAD_POS))

    def test_negative_detail_cap_is_rejected_before_any_requests(self):
        client = self.fake(self.bulk_rows())
        with self.assertRaises(ValueError):
            self.sync(client, dry_run=True, max_detail_requests=-1)
        self.assertEqual(client.calls, [])

    def test_mismatched_player_details_never_overwrite_another_players_record(self):
        client = self.fake(self.bulk_rows(p22=(R2, 1, played(10))),
                            {22: detail(30, TEAM[30], "FWD", {R1: (50, played(), [(8011, True, 50)])})})
        report = self.sync(client)
        self.assertEqual(report.requests.failures, ["player 22: mismatched Sport5 player ID 30"])
        self.assertEqual(report.detail_fetched, 0)
        self.assertEqual(self.doc(30)["points"], 2)

    def test_one_detail_request_serves_several_rounds(self):
        rows = self.bulk_rows(p22=(R2, 1, played(10)))
        details = {22: detail(22, TEAM[22], "MID", {R1: (5, played(90), [(8011, True, 5)]), R2: (1, played(10), [(8021, True, 1)])})}
        # Full sheets: everyone started in 801; only 22 (and fillers) in 802, so the others did not play there.
        self.games = round_games(R1, self.start, started=set(SQUAD_POS)) + \
            round_games(R2, self.start + timedelta(days=14), started={22})
        self.clock.t = datetime(2026, 10, 2, 10, 0, tzinfo=IL)
        client = self.fake(rows, details)
        self.sync(client, rounds=(R1, R2))
        self.assertEqual(client.count("Players/GetPlayerData"), 1)
        self.assertEqual((self.doc(22, R1)["points"], self.doc(22, R2)["points"]), (5, 1))

    def test_a_round_that_has_not_started_is_refused(self):
        self.games = round_games(R1, self.start) + [game(9001, R3, 1, 2, datetime(2026, 10, 14, 19, 45), finished=False)]
        with self.assertRaises(RoundNotPlayable):
            self.sync(self.fake(self.bulk_rows()), rounds=(R3,))
        self.assertEqual(self.db["official_round_points"].docs, [])

    def test_cli_dry_run_prints_coverage_and_writes_nothing(self):
        client = self.fake(self.bulk_rows())
        before = self.db.snapshot()
        out = io.StringIO()
        with mock.patch.object(cli, "create_client", lambda _s: FakeClient(self.db)), \
                mock.patch.object(cli, "Sport5Client", lambda *_a, **_k: _Closing(client)), \
                mock.patch.object(cli, "now_utc", lambda: self.clock.t.astimezone(UTC)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(["sync-round-points", "--round", str(R1), "--dry-run"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("dry run: nothing written", out.getvalue())
        self.assertIn(f"round {R1}: complete=True", out.getvalue())
        self.assertEqual(client.count("Players/GetPlayerData"), 0)
        self.assertEqual(nonempty(self.db.snapshot()), nonempty(before))  # reads may list empty collections


class _Closing:
    def __init__(self, inner):
        self.inner = inner

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def close(self):
        pass


SQ_IDS = [1, 10, 11, 12, 13, 20, 21, 22, 23, 30, 31, 2, 14, 24, 32]
SWAPPED = {14: 15, 24: 26, 32: 33}  # three_transfers(): bench 14->15, 24->26, 32->33


class ScoringTest(EntryTestCase):
    def setUp(self):
        super().setUp()
        self.points = OfficialPointsStore(self.db)
        self.results = MatchdayResultsStore(self.db)
        run(self.points.ensure_indexes())
        run(self.results.ensure_indexes())

    def put(self, rid, values=None, finality="final", default=2):
        """Official records for every squad player (and transfer targets): pid -> (points, participation[, evidence])."""
        for pid in set(SQ_IDS) | set(SWAPPED.values()):
            points, participation, *rest = (values or {}).get(pid, (default, "played"))
            rec = OfficialRecord(SEASON_ID, rid, pid, None, None, points, participation, rest[0] if rest else "round_stats",
                                 "present", None, None, "Players/GetTeamsAndPlayers", self.now.astimezone(UTC), True, finality)
            stored = run(self.points.get(season_id=SEASON_ID, round_id=rid, player_id=pid))
            run(self.points.write(rec.document(), stored, new_revision=stored is not None, now=self.now.astimezone(UTC)))

    def score(self, rid, dry_run=False):
        docs = run(TeamStore(self.db).season_team_docs(SEASON_ID))
        return run(score_round(docs, self.matchdays(), self.points, self.results, SEASON_ID, rid, self.now.astimezone(UTC),
                               dry_run=dry_run))

    def result(self, client, rid):
        return run(self.results.get(user_id=client.user.key, season_id=SEASON_ID, round_id=rid))

    def test_scores_the_saved_entry_and_never_writes_squads(self):
        self.lock_first_matchday()
        self.put(R1, {30: (7, "played")})
        teams_before = [dict(d) for d in self.db["fantasy_teams"].docs]
        [item] = [i for i in self.score(R1) if i.action != "skipped"]
        self.assertEqual((item.action, item.status, item.total, item.entry_round_id), ("new", "final", 10 * 2 + 14, R1))
        doc = self.result(self.alice, R1)
        self.assertEqual((doc["entry"]["round_id"], doc["entry"]["carried_forward"], doc["effective_captain_id"]), (R1, False, 30))
        self.assertEqual((doc["rules_version"], doc["revision"], len(doc["players"])), ("sport5-ucl-2026-12-03", 1, 15))
        self.assertEqual(self.db["fantasy_teams"].docs, teams_before)

    def test_saved_players_score_whatever_their_current_selectability(self):
        """Selectability (sport5_selection) and the local players collection only govern additions; a saved
        player Sport5 now hides, and who is no longer stored locally, still scores his official points."""
        self.lock_first_matchday()
        run(self.db["sport5_selection"].insert_one({"season_id": SEASON_ID, "round_id": R2, "selectable_ids": [1],
                                                    "not_in_roster_ids": [21], "club_not_in_round_ids": []}))
        self.db["players"].docs[:] = [d for d in self.db["players"].docs if d.get("id") != 21]  # no longer stored locally
        self.put(R1, {21: (6, "played")})
        self.score(R1)
        doc = self.result(self.alice, R1)
        line = next(p for p in doc["players"] if p["player_id"] == 21)
        self.assertEqual((line["official_points"], line["counted"], doc["total"]), (6, True, 10 * 2 + 6 + 2))

    def test_missed_matchdays_use_the_carried_forward_entry(self):
        self.lock_first_matchday()
        self.now = between(1)  # matchday 2 locked without a save
        self.put(R2)
        [item] = [i for i in self.score(R2) if i.action != "skipped"]
        self.assertEqual(item.entry_round_id, R1)
        self.assertTrue(self.result(self.alice, R2)["entry"]["carried_forward"])

    def test_later_entries_count_from_their_own_matchday(self):
        self.lock_first_matchday()
        self.saved(self.alice, three_transfers(), 1)  # matchday 2's entry
        self.now = between(1)
        self.put(R2, {15: (9, "played")})
        self.score(R2)
        doc = self.result(self.alice, R2)
        self.assertEqual(doc["entry"]["round_id"], R2)
        self.assertIn(15, [p["player_id"] for p in doc["players"]])  # the transferred-in bench player
        self.assertNotIn(14, [p["player_id"] for p in doc["players"]])

    def test_late_joiners_have_no_result_for_earlier_matchdays(self):
        self.lock_first_matchday()
        self.now = between(0)
        self.saved(self.bob, squad(), None)  # bob joins in matchday 2's window
        self.put(R1)
        items = self.score(R1)
        self.assertEqual(sorted(i.action for i in items), ["new", "skipped"])
        self.assertIsNone(self.result(self.bob, R1))

    def test_teams_sharing_players_are_scored_independently(self):
        self.saved(self.alice, squad(), None)
        self.saved(self.bob, squad(captain_id=31), None)
        self.now = between(0)
        self.put(R1, {30: (7, "played"), 31: (4, "played")})
        self.score(R1)
        self.assertEqual((self.result(self.alice, R1)["total"], self.result(self.bob, R1)["total"]), (9 * 2 + 7 + 4 + 7, 9 * 2 + 7 + 4 + 4))

    def test_rescoring_is_idempotent_and_corrections_are_revisions(self):
        self.lock_first_matchday()
        self.put(R1)
        self.score(R1)
        self.assertEqual([i.action for i in self.score(R1) if i.action != "skipped"], ["unchanged"])
        self.put(R1, {21: (6, "played")})  # Sport5 corrects one player's points
        self.assertEqual([i.action for i in self.score(R1) if i.action != "skipped"], ["corrected"])
        doc = self.result(self.alice, R1)
        self.assertEqual((doc["total"], doc["revision"]), (10 * 2 + 6 + 2, 2))  # 21 corrected to 6; captain 30 doubled (2)
        [old] = run(self.results.revisions(user_id=self.alice.user.key, season_id=SEASON_ID, round_id=R1))
        self.assertEqual((old["total"], old["revision"]), (24, 1))

    def test_missing_points_and_provisional_points(self):
        self.lock_first_matchday()
        self.put(R1, {12: (None, "no_data", "no_evidence")})
        [item] = [i for i in self.score(R1) if i.action != "skipped"]
        self.assertEqual((item.status, item.total), ("incomplete", None))
        self.put(R1, finality="provisional")
        [item] = [i for i in self.score(R1) if i.action != "skipped"]
        self.assertEqual((item.action, item.status), ("corrected", "provisional"))

    def test_dry_run_and_unlocked_rounds(self):
        self.lock_first_matchday()
        self.put(R1)
        before = self.db.snapshot()
        self.score(R1, dry_run=True)
        self.assertEqual(self.db.snapshot(), before)
        with self.assertRaises(RoundNotLocked):
            self.score(R3)


class PointsApiTest(EntryTestCase):
    def setUp(self):
        super().setUp()
        self.points = OfficialPointsStore(self.db)
        self.results = MatchdayResultsStore(self.db)
        self.native = played(90, Goals=(2, 9), YellowCards=(1, -1))
        self.native.pop("CleanGames")  # Sport5 did not send this category: not available, not zero
        rec = OfficialRecord(SEASON_ID, R1, 30, 7, "FWD", total(self.native), "played", "round_stats", "present", self.native, None,
                             "Players/GetTeamsAndPlayers", datetime(2026, 9, 18, tzinfo=UTC), True, "final")
        run(self.points.write(rec.document(), None, new_revision=False, now=datetime(2026, 9, 18, tzinfo=UTC)))

    def test_player_round_statistics_are_public_and_complete(self):
        anonymous = self.alice.__class__(self.alice.app)
        res = anonymous.get(f"/api/players/30/rounds/{R1}")
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual((body["status"], body["points"], body["participation"], body["finality"]), ("captured", 10, "played", "final"))
        self.assertEqual((body["completeness"], body["stats_row"], body["participation_evidence"]),
                         ("complete", "present", "round_stats"))
        stats = {s["key"]: s for s in body["stats"]}
        self.assertEqual((stats["goals"]["count"], stats["goals"]["official_points"], stats["goals"]["label"]), (2, 9, "שערים"))
        self.assertEqual((stats["yellow_cards"]["count"], stats["red_cards"]["count"]), (1, 0))
        self.assertEqual((stats["clean_sheets"]["available"], stats["clean_sheets"]["count"]), (False, None))
        self.assertEqual(body["category_points"], {"source": "sport5_statsData", "sum": 10, "equals_total": True})
        summary = anonymous.get("/api/players/30/rounds").json()
        self.assertEqual([(r["round_id"], r["completeness"]) for r in summary["rounds"]], [(R1, "complete")])
        missing = anonymous.get(f"/api/players/30/rounds/{R2}").json()
        self.assertEqual((missing["status"], missing["points"], missing["stats"], missing["completeness"], missing["stats_row"]),
                         ("not_captured", None, [], None, None))

    def test_historical_rounds_and_records_without_data(self):
        nothing = OfficialRecord(SEASON_ID, R2, 30, 7, "FWD", None, "no_data", "no_evidence", "absent", None, None,
                                 "Players/GetPlayerData", datetime(2026, 10, 2, tzinfo=UTC))
        run(self.points.write(nothing.document(), None, new_revision=False, now=datetime(2026, 10, 2, tzinfo=UTC)))
        anonymous = self.alice.__class__(self.alice.app)
        body = anonymous.get(f"/api/players/30/rounds/{R2}").json()
        self.assertEqual((body["status"], body["participation"], body["completeness"], body["points"], body["category_points"]),
                         ("captured", "no_data", "no_data", None, None))
        self.assertTrue(all(not row["available"] for row in body["stats"]) or body["stats"] == [])
        rounds = anonymous.get("/api/players/30/rounds").json()["rounds"]
        self.assertEqual([(r["round_id"], r["completeness"]) for r in rounds], [(R1, "complete"), (R2, "no_data")])

    def test_legacy_official_totals_and_match_categories_are_exposed_without_reconstruction(self):
        fixture = next(f for f in self.fixtures if f.round_id == R2)
        self.db["player_round_stats"].docs.extend([
            {"season_id": SEASON_ID, "player_id": 30, "round_id": R2, "source": "official", "points": 0},
            {"season_id": SEASON_ID, "player_id": 30, "round_id": R3, "source": "reconstructed", "points": 99},
            {"season_id": SEASON_ID + 1, "player_id": 30, "round_id": R3, "source": "official", "points": 88},
        ])
        self.db["player_match_stats"].docs.append({
            "season_id": SEASON_ID, "player_id": 30, "round_id": R2, "fixture_id": fixture.id,
            "source": "official", "points": 0, "has_played": True,
            "stats": played(70, GoalsAbsorbed=(3, -2), NewCategory=(0, 0)),
        })
        before = nonempty(self.db.snapshot())
        body = self.alice.get(f"/api/players/30/rounds/{R2}").json()
        self.assertEqual((body["points"], body["points_reported"], body["participation"]), (0, True, "played"))
        self.assertEqual((body["completeness"], body["finality"], body["captured_at"]), ("partial", None, None))
        self.assertEqual(body["stats"], [])  # A match breakdown is not invented round statistics.
        match = body["games"][0]
        rows = {r["key"]: r for r in match["stats"]}
        self.assertEqual((match["points"], rows["minutes_played"]["count"]), (0, 70))
        self.assertEqual(rows["sport5:NewCategory"]["count"], 0)
        self.assertEqual(self.alice.get(f"/api/players/30/rounds/{R3}").json()["status"], "not_captured")
        summary = self.alice.get("/api/players/30/rounds").json()["rounds"]
        self.assertEqual([r["round_id"] for r in summary], [R1, R2])
        self.assertEqual(nonempty(self.db.snapshot()), before)

    def test_modern_nulls_and_non_participation_override_legacy_totals(self):
        absent = OfficialRecord(SEASON_ID, R2, 31, 7, "FWD", None, "did_not_play", "not_in_any_match_squad",
                                "absent", None, None, "Players/GetTeamsAndPlayers", datetime(2026, 10, 2, tzinfo=UTC),
                                True, "final")
        run(self.points.write(absent.document(), None, new_revision=False, now=absent.captured_at))
        self.db["player_round_stats"].docs.append({
            "season_id": SEASON_ID, "player_id": 31, "round_id": R2, "source": "official", "points": 8})
        body = self.alice.get(f"/api/players/31/rounds/{R2}").json()
        self.assertEqual((body["points"], body["points_reported"], body["participation"]), (None, False, "did_not_play"))

    def test_unmapped_legacy_match_is_flagged_and_never_attached_to_the_wrong_round(self):
        fixture = next(f for f in self.fixtures if f.round_id == R1)
        self.db["player_match_stats"].docs.append({
            "season_id": SEASON_ID, "player_id": 30, "round_id": R2, "fixture_id": fixture.id,
            "source": "official", "points": 25, "has_played": True, "stats": played(),
        })
        body = self.alice.get(f"/api/players/30/rounds/{R2}").json()
        self.assertEqual((body["points"], body["games"]), (None, []))
        self.assertTrue(body["conflicts"])

    def test_modern_per_match_category_statistics_are_not_discarded(self):
        self.db["official_round_points"].docs[0]["games"] = [
            {"fixture_id": 123, "team_id": 7, "has_played": True, "points": 10, "native_stats": self.native}]
        body = self.alice.get(f"/api/players/30/rounds/{R1}").json()
        goals = next(s for s in body["games"][0]["stats"] if s["key"] == "goals")
        self.assertEqual((goals["count"], goals["official_points"]), (2, 9))

    def test_older_empty_stats_are_partial_even_if_the_stored_flag_says_complete(self):
        self.db["official_round_points"].docs[0]["native_stats"] = {}
        before = nonempty(self.db.snapshot())
        body = self.alice.get(f"/api/players/30/rounds/{R1}").json()
        self.assertEqual((body["completeness"], body["finality"]), ("partial", "provisional"))
        summary = self.alice.get("/api/players/30/rounds").json()["rounds"][0]
        self.assertEqual(summary["completeness"], "partial")
        self.assertEqual(nonempty(self.db.snapshot()), before)

    def test_inferred_non_participation_is_never_a_reported_zero(self):
        absent = OfficialRecord(SEASON_ID, R2, 31, 7, "FWD", None, "did_not_play", "not_in_any_match_squad", "absent", None,
                                None, "Players/GetTeamsAndPlayers", datetime(2026, 10, 2, tzinfo=UTC), True, "final")
        unused_bench = OfficialRecord(SEASON_ID, R2, 32, 7, "FWD", 0, "did_not_play", "round_stats+match_sheet_bench_unused",
                                      "present", unused(), None, "Players/GetTeamsAndPlayers", datetime(2026, 10, 2, tzinfo=UTC),
                                      True, "final")
        for rec in (absent, unused_bench):
            run(self.points.write(rec.document(), None, new_revision=False, now=datetime(2026, 10, 2, tzinfo=UTC)))
        anonymous = self.alice.__class__(self.alice.app)
        a = anonymous.get(f"/api/players/31/rounds/{R2}").json()
        self.assertEqual((a["points"], a["points_reported"], a["participation_basis"], a["stats"], a["category_points"]),
                         (None, False, "inferred_from_complete_match_sheets", [], None))
        b = anonymous.get(f"/api/players/32/rounds/{R2}").json()
        self.assertEqual((b["points"], b["points_reported"], b["participation_basis"], b["category_points"]["sum"]),
                         (0, True, "reported", 0))
        self.assertEqual(anonymous.get("/api/players/31/rounds").json()["rounds"][0]["points_reported"], False)

    def test_reads_write_nothing_and_writes_are_not_allowed(self):
        before = nonempty(self.db.snapshot())
        self.alice.get(f"/api/players/30/rounds/{R1}")
        self.alice.get("/api/players/30/rounds")
        self.alice.get("/api/me/results")
        self.assertEqual(nonempty(self.db.snapshot()), before)  # the in-memory fake lists a collection once it is read
        for method in ("post", "put", "delete"):
            self.assertEqual(getattr(self.alice, method)(f"/api/players/30/rounds/{R1}").status_code, 405)
            self.assertEqual(getattr(self.alice, method)("/api/me/results").status_code, 405)

    def test_results_are_private_to_the_signed_in_user(self):
        doc = {"user_id": self.alice.user.key, "team_id": 1, "season_id": SEASON_ID, "round_id": R1, "status": "final",
               "total": 30, "entry": {"round_id": R1, "committed_at": datetime(2026, 9, 1, tzinfo=UTC)}, "players": []}
        run(self.results.write(doc, None, new_revision=False, now=datetime(2026, 9, 18, tzinfo=UTC)))
        anonymous = self.alice.__class__(self.alice.app)
        self.assertEqual(anonymous.get("/api/me/results").status_code, 401)
        mine = self.alice.get("/api/me/results").json()["results"]
        self.assertEqual([(r["round_id"], r["total"], r["status"]) for r in mine], [(R1, 30, "final")])
        self.assertEqual(self.bob.get("/api/me/results").json()["results"], [])
        self.assertEqual(self.alice.get("/api/me/results?user_id=" + str(self.bob.user.key)).json()["results"][0]["total"], 30)

    def test_scoring_data_failures_never_block_the_transfer_window(self):
        self.db.fail_on["official_round_points.find"] = OperationFailure("down")
        self.db.fail_on["matchday_results.find"] = OperationFailure("down")
        self.now = between(0)  # after matchday 1's 08:00 reopening
        window = self.alice.get("/api/transfer-window").json()["window"]
        self.assertEqual((window["state"], window["editable"]), ("open", True))
        self.assertEqual(self.save(self.alice, squad(), None).status_code, 200)
