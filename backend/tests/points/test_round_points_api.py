"""GET /api/rounds/{round_id}/points: one matchday's official records for a squad's players (the My Team pitch).

The pitch shows a missing value as 0; that is the frontend's presentation only. These tests pin that the API keeps
"not reported", "reported zero", negative points and "did not play" apart, writes nothing, and reflects corrections.
"""
from __future__ import annotations

from datetime import UTC, datetime

from app.repositories.scoring import OfficialPointsStore
from app.services.official_points import OfficialRecord
from tests.points.sport5_fakes import played, total
from tests.points.test_sync_scoring_api import nonempty, run
from tests.teams.data import SEASON_ID
from tests.teams.test_round_entries import R1, R2, EntryTestCase

EVENING_1 = datetime(2026, 10, 1, 21, 0, tzinfo=UTC)
BULK = "Players/GetTeamsAndPlayers"


class RoundPointsApiTest(EntryTestCase):
    def setUp(self):
        super().setUp()
        self.store = OfficialPointsStore(self.db)
        scorer = played(90, Goals=(1, 5))
        blank = played(90)
        sent_off = played(30, RedCards=(1, -3))
        self.write(OfficialRecord(SEASON_ID, R2, 30, 7, "FWD", total(scorer), "played", "round_stats", "present", scorer,
                                  None, BULK, EVENING_1, False, "provisional"))
        self.write(OfficialRecord(SEASON_ID, R2, 31, 7, "FWD", 0, "played", "round_stats", "present", blank,
                                  None, BULK, EVENING_1, False, "provisional"))
        self.write(OfficialRecord(SEASON_ID, R2, 32, 7, "FWD", total(sent_off), "played", "round_stats", "present", sent_off,
                                  None, BULK, EVENING_1, False, "provisional"))
        # Club plays on the second evening: captured, but nothing known yet.
        self.write(OfficialRecord(SEASON_ID, R2, 33, 8, "FWD", None, "no_data", "no_evidence", "absent", None,
                                  None, BULK, EVENING_1, False, "provisional"))
        # Unused substitute in a finished match: did not play, no points reported.
        self.write(OfficialRecord(SEASON_ID, R2, 20, 7, "MID", None, "did_not_play", "match_sheet_bench_unused", "absent",
                                  None, None, BULK, EVENING_1, False, "provisional"))
        self.anonymous = self.alice.__class__(self.alice.app)

    def write(self, rec, stored=None, *, new_revision=False):
        run(self.store.write(rec.document(), stored, new_revision=new_revision, now=rec.captured_at))

    def get(self, round_id, ids, client=None):
        return (client or self.anonymous).get(f"/api/rounds/{round_id}/points?player_ids={ids}")

    def players(self, round_id, ids):
        res = self.get(round_id, ids)
        self.assertEqual(res.status_code, 200, res.text)
        return {p["player_id"]: p for p in res.json()["players"]}

    def test_first_evening_keeps_positive_zero_negative_missing_and_did_not_play_apart(self):
        rows = self.players(R2, "30,31,32,33,20,21")
        self.assertEqual((rows[30]["points"], rows[30]["points_reported"]), (7, True))
        self.assertEqual((rows[31]["points"], rows[31]["points_reported"], rows[31]["participation"]), (0, True, "played"))
        self.assertEqual((rows[32]["points"], rows[32]["points_reported"]), (-2, True))
        self.assertEqual((rows[33]["points"], rows[33]["points_reported"], rows[33]["participation"], rows[33]["completeness"]),
                         (None, False, "no_data", "no_data"))
        self.assertEqual((rows[20]["points"], rows[20]["points_reported"], rows[20]["participation"]),
                         (None, False, "did_not_play"))
        self.assertNotIn(21, rows)  # no historical record: absent, never an invented zero
        self.assertTrue(all(r["finality"] == "provisional" and r["round_id"] == R2 for r in rows.values()))

    def test_one_request_for_the_whole_squad_only_returns_the_requested_round_and_season(self):
        self.write(OfficialRecord(SEASON_ID, R1, 30, 7, "FWD", 12, "played", "round_stats", "present", played(90), None,
                                  BULK, EVENING_1, True, "final"))
        self.db["official_round_points"].docs.append({**self.db["official_round_points"].docs[0], "_id": "other-season",
                                                      "season_id": SEASON_ID + 1, "points": 99})
        res = self.get(R2, "30, 31,30")
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual((body["season_id"], body["round_id"]), (SEASON_ID, R2))
        self.assertEqual([(p["player_id"], p["points"]) for p in body["players"]], [(30, 7), (31, 0)])
        self.assertEqual(self.players(R1, "30")[30]["points"], 12)  # each matchday stands alone; no fallback
        self.assertEqual(self.players(R1, "31"), {})
        self.assertEqual(res.headers["cache-control"], "no-store")  # corrections are never served stale

    def test_a_matchday_with_nothing_captured_yet_returns_no_players(self):
        self.db["official_round_points"].docs.clear()
        self.assertEqual(self.players(R2, "30,31,32"), {})

    def test_reading_writes_nothing_and_is_public(self):
        before = nonempty(self.db.snapshot())
        self.assertEqual(self.get(R2, "30,31", client=self.alice).status_code, 200)
        self.assertEqual(self.get(R2, "30,31").status_code, 200)
        self.assertEqual(nonempty(self.db.snapshot()), before)

    def test_a_late_correction_is_served_with_its_new_revision_and_the_old_one_is_kept(self):
        stored = self.db["official_round_points"].docs[0]
        corrected = played(90, Goals=(1, 5), Assists=(1, 3))
        self.write(OfficialRecord(SEASON_ID, R2, 30, 7, "FWD", total(corrected), "played", "round_stats", "present", corrected,
                                  None, BULK, datetime(2026, 10, 3, tzinfo=UTC), True, "final"), stored, new_revision=True)
        row = self.players(R2, "30")[30]
        self.assertEqual((row["points"], row["revision"], row["finality"]), (10, 2, "final"))
        self.assertEqual([d["points"] for d in self.db["official_round_point_revisions"].docs], [7])

    def test_older_empty_statistics_are_reported_partial_like_player_details(self):
        self.db["official_round_points"].docs[0]["native_stats"] = {}
        row = self.players(R2, "30")[30]
        self.assertEqual((row["completeness"], row["finality"], row["points"]), ("partial", "provisional", 7))
        detail = self.anonymous.get(f"/api/players/30/rounds/{R2}").json()
        self.assertEqual((detail["completeness"], detail["finality"]), (row["completeness"], row["finality"]))

    def test_player_details_still_say_missing_where_the_pitch_shows_zero(self):
        detail = self.anonymous.get(f"/api/players/33/rounds/{R2}").json()
        self.assertEqual((detail["points"], detail["points_reported"], detail["completeness"]), (None, False, "no_data"))
        none = self.anonymous.get(f"/api/players/21/rounds/{R2}").json()
        self.assertEqual((none["status"], none["points"]), ("not_captured", None))

    def test_rejects_missing_malformed_or_oversized_player_lists(self):
        for ids in ("", "abc", "1,x", "0", "-4", ",".join(str(i) for i in range(1, 32))):
            self.assertEqual(self.get(R2, ids).status_code, 422, ids)
        self.assertEqual(self.anonymous.get(f"/api/rounds/{R2}/points").status_code, 422)
        self.assertEqual(self.get(R2, ",".join(str(i) for i in range(1, 31))).status_code, 200)
