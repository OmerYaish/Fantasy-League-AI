"""POST /api/recommendations: legal candidates for the clicked slot, best first by the selected model, with no model
value in the response; unavailable states; nothing written. Synthetic season (tests/teams/data.py)."""
import json
import unittest
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from app.api.auth import get_now, get_settings
from app.main import app
from app.prediction.gradient_boosting import EXPERIMENTS as GB_EXPERIMENTS
from app.prediction.historical_labels import MODEL_ID
from app.services.recommendation_predictions import PredictionCache, PredictionsUnavailable
from tests.db.fake_mongo import FakeDatabase
from tests.teams.data import MD1, approve, seed, squad
from tests.teams.test_teams_api import settings

IL = ZoneInfo("Asia/Jerusalem")
OPEN = datetime(2026, 3, 1, 12, 0, tzinfo=IL)  # before matchday 1 locks (10 March 19:15)
FP = GB_EXPERIMENTS["gb_v4_two_stage"].fingerprint
ALLOWED = {"player_id", "name", "team_id", "club", "position", "price"}


def without(sq, pos, pid):
    sq["starters"][pos] = [p for p in sq["starters"][pos] if p != pid]
    return sq


class ApiCase(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        seed(self.db)
        self.db["seasons"].docs[0]["transfer_window_end"] = datetime(2026, 3, 10, 19, 15)  # Sport5 local time
        self.db["teams"].docs[:] = [{"_id": t, "season_id": 77, "id": t, "name": f"Club {t}", "logo_url": None,
                                     "shirt_url": None, "page_url": None}
                                    for t in range(1, 11)]
        self.now = OPEN
        previous = getattr(app.state, "db", None), getattr(app.state, "recommendation_predictions", None)
        app.state.db = self.db
        app.dependency_overrides[get_settings] = settings
        app.dependency_overrides[get_now] = lambda: self.now
        self.addCleanup(app.dependency_overrides.clear)
        self.addCleanup(setattr, app.state, "db", previous[0])
        self.addCleanup(setattr, app.state, "recommendation_predictions", previous[1])
        self.values = {23: 3.0, 25: 5.0, 40: 9.0, 30: 1.0, 31: 2.0, 32: 8.0}
        self.builds = 0

        async def builder(repo, deadline, now):
            self.builds += 1
            rows = [{"player_id": pid, "expected_points": v, "abstained": False} for pid, v in self.values.items()]
            return {"season_id": 77, "round_id": deadline.round_id, "fingerprints": {"inputs_sha256": "x"},
                    "models": {MODEL_ID: {"name": MODEL_ID, "version": f"4.0+{FP}+historical_labels_v1",
                                          "config_fingerprint": FP, "predictions": rows,
                                          "fit_summary": {"label_policy": "historical_labels_v1", "feature_policy": None}}}}
        self.builder = builder
        app.state.recommendation_predictions = PredictionCache(builder)
        self.client = TestClient(app)

    def post(self, sq, kind="starter", position="MID"):
        return self.client.post("/api/recommendations", json={"squad": sq, "slot": {"kind": kind, "position": position}})


class RecommendationsApiTest(ApiCase):

    def test_legal_players_best_first_with_card_fields_only(self):
        res = self.post(without(squad(), "MID", 23))
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual((body["status"], body["round_id"]), ("ok", MD1))
        # 25 (5.0) before 23 (3.0); 40 (9.0) is a third club-1 player (GK 1 and DEF 10): illegal; 60 has no price.
        self.assertEqual([p["player_id"] for p in body["players"]], [25, 23])
        self.assertTrue(all(set(p) == ALLOWED for p in body["players"]))
        self.assertEqual(body["players"][0]["club"], "Club 9")
        self.assertEqual(res.headers["cache-control"], "no-store")

    def test_no_model_value_appears_anywhere_in_the_response(self):
        text = self.post(without(squad(), "MID", 23)).text
        for v in ("5.0", "3.0", "expected", "points", "score", "prediction", "rank"):
            self.assertNotIn(v, text)
        self.assertEqual(set(json.loads(text)), {"status", "round_id", "players"})

    def test_a_bench_slot_takes_its_position_and_players_already_selected_are_excluded(self):
        sq = squad()
        sq["bench"]["FWD"] = None
        ids = [p["player_id"] for p in self.post(sq, "bench", "FWD").json()["players"]]
        self.assertEqual(ids, [32])  # 30, 31 are in the squad; 32 (club 8, with 31) is the second club-8 player
        self.assertEqual(self.post(squad(), "bench", "FWD").json()["players"], [])  # slot taken

    def test_players_without_a_prediction_are_never_ranked(self):
        del self.values[25]
        self.assertEqual([p["player_id"] for p in self.post(without(squad(), "MID", 23)).json()["players"]], [23])

    def test_predictions_are_built_once_and_reused(self):
        self.post(without(squad(), "MID", 23))
        self.post(without(squad(), "DEF", 12), position="DEF")
        self.assertEqual(self.builds, 1)

    def test_locked_window_and_missing_selection_are_unavailable(self):
        self.now = datetime(2026, 3, 10, 20, 0, tzinfo=IL)
        self.assertEqual(self.post(without(squad(), "MID", 23)).json(), {"status": "unavailable", "reason": "window_locked", "players": []})
        self.now = OPEN
        self.db["sport5_selection"].docs.clear()
        self.assertEqual(self.post(without(squad(), "MID", 23)).json()["reason"], "selection_unavailable")

    def test_failed_inference_is_unavailable_and_never_falls_back(self):
        async def failing(repo, deadline, now):
            raise RuntimeError("boom")
        app.state.recommendation_predictions = PredictionCache(failing)
        self.assertEqual(self.post(without(squad(), "MID", 23)).json(),
                         {"status": "unavailable", "reason": "inference_failed", "players": []})

        async def wrong_model(repo, deadline, now):
            raise PredictionsUnavailable("model_mismatch")
        app.state.recommendation_predictions = PredictionCache(wrong_model)
        self.assertEqual(self.post(without(squad(), "MID", 23)).json()["reason"], "model_mismatch")

    def test_invalid_drafts_and_slots_are_refused(self):
        bad = squad()
        bad["starters"]["FWD"] = [1, 31]  # a goalkeeper up front
        self.assertEqual(self.post(bad).status_code, 422)
        self.assertEqual(self.post(squad(), "pitch", "MID").status_code, 422)
        self.assertEqual(self.client.post("/api/recommendations", json={"squad": squad()}).status_code, 422)

    def test_guests_can_ask_and_nothing_is_written(self):
        before = {name: json.dumps(c.docs, default=str, sort_keys=True) for name, c in self.db._collections.items()}
        self.assertEqual(self.post(without(squad(), "MID", 23)).status_code, 200)
        after = {name: json.dumps(c.docs, default=str, sort_keys=True) for name, c in self.db._collections.items()}
        self.assertEqual({k: v for k, v in after.items() if k in before}, before)
        self.assertTrue(all(after[k] == "[]" for k in set(after) - set(before)))  # only reads (empty collections)


class WarmUpTest(ApiCase):
    """The start-up build uses the endpoint's gate: nothing is built while the window is locked."""

    def warm(self, now):
        import asyncio
        from unittest import mock

        from app.api import recommendations as rec
        app.state.recommendation_predictions = PredictionCache(self.builder)
        with mock.patch("app.services.deadlines.now_utc", lambda: now.astimezone(UTC)):
            asyncio.run(rec.warm(app, delay=0))

    def test_builds_once_while_the_window_is_open_and_requests_reuse_it(self):
        self.warm(OPEN)
        self.assertEqual(self.builds, 1)
        self.assertEqual(self.post(without(squad(), "MID", 23)).json()["status"], "ok")
        self.assertEqual(self.builds, 1)

    def test_builds_nothing_while_the_window_is_locked(self):
        self.warm(datetime(2026, 3, 10, 20, 0, tzinfo=IL))
        self.assertEqual(self.builds, 0)

    def test_without_a_database_it_does_nothing(self):
        app.state.db = None
        self.warm(OPEN)
        self.assertEqual(self.builds, 0)
