import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app.api import fantasy_data
from app.ingestion.uefa_portraits import (
    SeasonLine,
    Sport5Player,
    UefaPlayer,
    classify_image,
    current_matchday,
    hebrew_skeleton,
    jpeg_size,
    latin_skeleton,
    mapping_document,
    match_players,
    name_similarity,
    parse_uefa_players,
    portrait_url,
    stats_agree,
)
from app.main import app
from app.models.fantasy import Player
from app.repositories.fantasy import to_document
from app.services.portrait_sync import find_config_value, mapping_path
from app.services.portraits import PortraitStore
from tests.db.fake_mongo import FakeDatabase
from tests.db.test_sync import approve_selection, sync_fake
from tests.ingestion.payloads import SEASON_ID

CLUB = 50051
NO_MINUTES = SeasonLine(0, 0, 0, 0, 0)


def s5(pid: int, name: str, pos: int = 3, stats: SeasonLine = NO_MINUTES, team: int = 143) -> Sport5Player:
    return Sport5Player(pid, team, name, pos, stats)


def uefa(uid: str, name: str, pos: int = 3, stats: SeasonLine = NO_MINUTES, club: int = CLUB, active: bool = True) -> UefaPlayer:
    return UefaPlayer(uid, (name,), club, pos, stats, active)


def match(sport5: list[Sport5Player], uefa_players: list[UefaPlayer]):
    return {m.sport5_player_id: m for m in match_players(sport5, uefa_players, {143: CLUB})}


class NameTest(unittest.TestCase):
    def test_skeletons_line_up_across_scripts(self):
        self.assertEqual(hebrew_skeleton("קיליאן אמבפה"), latin_skeleton("Kylian Mbappé"))
        self.assertEqual(hebrew_skeleton("ג`וד בלינגהאם"), latin_skeleton("Jude Bellingham"))  # Sport5 writes the geresh as `
        self.assertEqual(hebrew_skeleton("בנג׳מין ששקו"), latin_skeleton("Benjamin Šeško"))  # ש ש: two sounds, not a double
        self.assertEqual(latin_skeleton("Ødegaard"), latin_skeleton("Odegaard"))

    def test_letters_split_by_a_vowel_are_not_merged(self):
        self.assertEqual(hebrew_skeleton("דויד"), "DD")
        self.assertGreater(name_similarity("דויד ראיה", ["David Raya"]), 0.9)

    def test_similarity(self):
        self.assertEqual(name_similarity("מרכוס רשפורד", ["Marcus Rashford"]), 1.0)
        self.assertGreater(name_similarity("ויניסיוס", ["Vinicius Junior"]), 0.85)  # one-word name
        self.assertLess(name_similarity("מרכוס רשפורד", ["Kylian Mbappé"]), 0.3)


class StatsTest(unittest.TestCase):
    def test_agreement_tolerates_counting_differences(self):
        self.assertTrue(stats_agree(SeasonLine(255, 3, 1, 0, 0), SeasonLine(229, 3, 1, 0, 0)))  # minutes counted differently
        self.assertTrue(stats_agree(SeasonLine(180, 1, 4, 0, 0), SeasonLine(180, 1, 5, 0, 0)))  # one assist credited differently

    def test_contradictions(self):
        self.assertFalse(stats_agree(SeasonLine(270, 0, 0, 0, 0), SeasonLine(0, 0, 0, 0, 0)))
        self.assertFalse(stats_agree(SeasonLine(270, 3, 0, 0, 0), SeasonLine(270, 0, 0, 0, 0)))
        self.assertFalse(stats_agree(SeasonLine(360, 0, 0, 0, 0), SeasonLine(90, 0, 0, 0, 0)))

    def test_nothing_to_compare(self):
        self.assertIsNone(stats_agree(NO_MINUTES, NO_MINUTES))
        self.assertIsNone(stats_agree(SeasonLine(90, 1, 0, 0, 0), SeasonLine(90, 0, 0, 0, 0)))  # neither agree nor contradict


class MatchTest(unittest.TestCase):
    def test_name_and_stats(self):
        m = match([s5(1, "פיל פודן", stats=SeasonLine(255, 3, 1, 0, 0))],
                  [uefa("u1", "Phil Foden", stats=SeasonLine(229, 3, 1, 0, 0)), uefa("u2", "Rodri")])[1]
        self.assertEqual((m.status, m.uefa_player_id, m.confidence), ("matched", "u1", "name_and_stats"))

    def test_whole_name_without_statistics(self):
        m = match([s5(1, "לוקה רג`יאני", pos=2)], [uefa("u1", "Luca Reggiani", pos=2)])[1]
        self.assertEqual((m.status, m.confidence), ("matched", "name"))

    def test_surname_alone_is_not_enough_without_statistics(self):
        m = match([s5(1, "איניגו מרטינס", pos=2)], [uefa("u1", "Gerard Martin", pos=2)])[1]
        self.assertNotEqual(m.status, "matched")

    def test_departed_player_is_unmatched(self):
        m = match([s5(1, "רפאל וראן", pos=2)], [uefa("u1", "Youri Tielemans")])[1]
        self.assertEqual(m.status, "unmatched")
        self.assertIsNone(m.uefa_player_id)

    def test_similar_names_are_ambiguous(self):
        m = match([s5(1, "פבלו גונסאלס")], [uefa("u1", "Pablo Gonzalez"), uefa("u2", "Pablo Gonzales")])[1]
        self.assertEqual(m.status, "ambiguous")

    def test_namesake_sharing_only_the_surname_does_not_block(self):
        m = match([s5(1, "ז`ואן מרטינס", pos=2)], [uefa("u1", "Joan Martinez", pos=2), uefa("u2", "Sergio Martinez", pos=2)])[1]
        self.assertEqual((m.status, m.uefa_player_id), ("matched", "u1"))

    def test_statistics_pick_one_of_two_identical_names(self):
        played = SeasonLine(158, 0, 0, 0, 0)
        m = match([s5(1, "ארון וואן-ביסאקה", pos=2, stats=played)],
                  [uefa("u1", "Aaron Wan-Bissaka", pos=2, stats=played), uefa("u2", "Aaron Wan-Bissaka", pos=2, active=False)])[1]
        self.assertEqual((m.status, m.uefa_player_id), ("matched", "u1"))

    def test_contradicting_statistics_block_a_name_match(self):
        m = match([s5(1, "פיל פודן", stats=SeasonLine(300, 2, 0, 0, 0))], [uefa("u1", "Phil Foden", stats=NO_MINUTES)])[1]
        self.assertEqual(m.status, "ambiguous")

    def test_one_uefa_player_claimed_by_two_different_players(self):
        result = match([s5(1, "פדרי"), s5(2, "פדרו")], [uefa("u1", "Pedri")])
        claimed = [m for m in result.values() if m.uefa_player_id == "u1"]
        self.assertTrue(claimed)
        self.assertTrue(all(m.status != "matched" for m in claimed))

    def test_sport5_listing_the_same_player_twice(self):
        result = match([s5(1, "קאן אייאן", pos=2), s5(2, "קאהן אייהן", pos=2)], [uefa("u1", "Kaan Ayhan", pos=2)])
        self.assertEqual([result[1].status, result[2].status], ["matched", "matched"])
        self.assertEqual(result[1].uefa_player_id, result[2].uefa_player_id)

    def test_other_club_is_never_considered(self):
        m = match([s5(1, "פיל פודן")], [uefa("u1", "Phil Foden", club=52919)])[1]
        self.assertEqual(m.status, "unmatched")

    def test_unmapped_club(self):
        m = match([s5(1, "פיל פודן", team=999)], [uefa("u1", "Phil Foden")])[1]
        self.assertEqual((m.status, m.reason), ("unmatched", "club has no UEFA mapping"))


class FeedTest(unittest.TestCase):
    def test_parse_players(self):
        feed = {"data": {"value": {"playerList": [{
            "id": "250103758", "pDName": "E. Haaland", "pFName": "Erling Haaland", "latinName": "Erling Haaland", "tId": "52919",
            "skill": 4, "minsPlyd": 360, "gS": 5, "assist": 0, "yC": 1, "rC": 0, "isActive": 1}]}}}
        [p] = parse_uefa_players(feed)
        self.assertEqual((p.id, p.club_id, p.position_code, p.active), ("250103758", 52919, 4, True))
        self.assertEqual(p.names, ("Erling Haaland", "E. Haaland"))
        self.assertEqual(p.stats, SeasonLine(360, 5, 0, 1, 0))

    def test_current_matchday_and_url(self):
        feed = {"data": {"value": [{"mdId": 5, "mdIsCurrent": 0}, {"mdId": 6, "mdIsCurrent": 1}]}}
        self.assertEqual(current_matchday(feed), 6)
        self.assertEqual(portrait_url("https://img/324x324/", "250103758", 0.54), "https://img/324x324/250103758.jpg?v=0.54")
        self.assertEqual(find_config_value({"a": [{"END_POINT_PLAYER_IMAGE": "x"}]}, "END_POINT_PLAYER_IMAGE"), "x")

    def test_image_status(self):
        self.assertEqual(classify_image(404, None, None), "missing")
        self.assertEqual(classify_image(200, 75, 75), "low_res")
        self.assertEqual(classify_image(206, 324, 324), "ok")
        self.assertEqual(classify_image(None, None, None), "unchecked")
        sof = bytes([0xFF, 0xD8, 0xFF, 0xC0, 0x00, 0x11, 0x08, 0x01, 0x44, 0x01, 0x44, 0x03])
        self.assertEqual(jpeg_size(sof), (324, 324))


class MappingFileTest(unittest.TestCase):
    def document(self):
        results = match_players([s5(10, "פיל פודן"), s5(11, "רפאל וראן"), s5(12, "קאן אייאן", pos=2), s5(20, "פבלו גונסאלס")],
                                [uefa("u1", "Phil Foden", stats=NO_MINUTES), uefa("u2", "Kaan Ayhan", pos=2),
                                 uefa("u3", "Pablo Gonzalez"), uefa("u4", "Pablo Gonzales")], {143: CLUB})
        urls = {"u1": "https://img/u1.jpg", "u2": "https://img/u2.jpg"}
        return mapping_document(results, SEASON_ID, urls, {"u2": "missing"}, {"note": "test"}, datetime(2026, 12, 2, tzinfo=UTC))

    def test_document_lists_only_matched_players_as_portraits(self):
        doc = self.document()
        self.assertEqual(set(doc["portraits"]), {"10", "12"})
        self.assertEqual(doc["portraits"]["10"]["uefa_player_id"], "u1")
        self.assertEqual(doc["summary"]["portraits_shown"], 1)
        self.assertEqual([r["sport5_player_id"] for r in doc["ambiguous"]], [20])
        self.assertEqual([r["sport5_player_id"] for r in doc["unmatched"]], [11])

    def test_store_serves_loadable_portraits_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            mapping_path(Path(tmp), SEASON_ID).write_text(json.dumps(self.document()), encoding="utf-8")
            self.assertEqual(PortraitStore(Path(tmp)).urls(SEASON_ID), {10: "https://img/u1.jpg"})
            self.assertEqual(PortraitStore(Path(tmp), enabled=False).urls(SEASON_ID), {})
            self.assertEqual(PortraitStore(Path(tmp)).urls(SEASON_ID + 1), {})


class TrackedMappingTest(unittest.TestCase):
    """The committed mapping must load without a sync and only point at UEFA's portrait CDN."""

    def test_committed_mapping_loads(self):
        from app.core.config import settings

        path = mapping_path(settings.uefa_portraits_dir, 12)
        if not path.exists():
            self.skipTest("no local portrait mapping")
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(doc["sport5_season_id"], 12)
        urls = PortraitStore(settings.uefa_portraits_dir).urls(12)
        self.assertEqual(len(urls), doc["summary"]["portraits_shown"])
        self.assertTrue(all(isinstance(pid, int) for pid in urls))
        self.assertTrue(all(u.startswith("https://img.uefa.com/imgml/TP/players/") and ".jpg" in u for u in urls.values()))


class ApiTest(unittest.TestCase):
    def setUp(self):
        db = FakeDatabase()
        sync_fake(db)
        approve_selection(db)
        previous_db, previous_store = getattr(app.state, "db", None), fantasy_data.portrait_store
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        mapping_path(Path(tmp.name), SEASON_ID).write_text(json.dumps({"portraits": {
            "10": {"url": "https://img/p10.jpg", "image_status": "ok"},
            "11": {"url": "https://img/p11.jpg", "image_status": "missing"}}}), encoding="utf-8")
        app.state.db, fantasy_data.portrait_store = db, PortraitStore(Path(tmp.name))
        self.addCleanup(setattr, app.state, "db", previous_db)
        self.addCleanup(setattr, fantasy_data, "portrait_store", previous_store)
        self.api = TestClient(app)

    def test_players_carry_portraits_beside_the_sport5_image(self):
        body = {p["id"]: p for p in self.api.get("/api/players").json()}
        self.assertEqual(body[10]["portrait_url"], "https://img/p10.jpg")
        self.assertIsNone(body[11]["portrait_url"])  # UEFA has no image for this player
        self.assertIsNone(body[12]["portrait_url"])  # not matched
        self.assertIn("image_url", body[10])
        self.assertEqual(self.api.get("/api/players/10").json()["player"]["portrait_url"], "https://img/p10.jpg")

    def test_portrait_is_never_stored_with_the_player(self):
        player = Player.model_validate({**self.api.get("/api/players/10").json()["player"]})
        self.assertNotIn("portrait_url", to_document(player))


if __name__ == "__main__":
    unittest.main()
