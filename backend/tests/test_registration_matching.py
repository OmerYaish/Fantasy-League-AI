import unittest

from app.services.registration_matching import (
    OfficialPlayer,
    S365Player,
    clean_official_name,
    decide,
    latin_tier,
    link_sport5_to_365,
    load_365,
    load_official,
    map_clubs,
)

CLUB = 143
TEAMS = {CLUB: "ריאל מדריד"}
URL = "https://www.uefa.com/uefachampionsleague/clubs/50051/squad/"


def off(uid, name, lst="A"):
    return OfficialPlayer(uid, name, lst, CLUB, "Real Madrid", URL)


OFFICIAL = {o.uefa_id: o for o in [
    off("250076574", "Kylian Mbappé"),
    off("250134063", "Odin Bjørtuft"),  # official id; UEFA Fantasy uses 250187215 for him
    off("250201112", "Tim Binder", "B"),
    off("250160990", "Diego Callai"),
    off("250224000", "Clay Atkins", "B"),
    off("250225023", "Allan Elias"),
    off("250159919", "Pepê"),
]}
S365 = {t.id: t for t in [
    S365Player(1, "קיליאן אמבפה", "Kylian Mbappé", CLUB, 4, 10),
    S365Player(2, "אודין ביורטופט", "Odin Bjørtuft", CLUB, 2, 4),
    S365Player(3, "דייגו קאליי", "Diego Calai", CLUB, 2, 41),
    S365Player(4, "פפה", "Pepê", CLUB, 4, 11),
    S365Player(5, "פרלאן מנדי", "Ferland Mendy", CLUB, 2, 23),
]}


def player(pid, name, shirt=None, pos=None):
    return {"id": pid, "team_id": CLUB, "name": name, "shirt_number": shirt, "position_code": pos}


PLAYERS = [
    player(1440, "קיליאן אמבפה", 9, 4),
    player(4467, "אודין ביורטאפט", 4, 2),
    player(7327, "טים בינדר", 40, 3),
    player(3194, "דייגו קלאי", 41, 2),
    player(4821, "דייגו קלאי", 41, 2),
    player(1507, "פפה", 3, 2),
    player(1523, "פפה", 11, 4),
    player(938, "פרלאן מנדי", 23, 2),
    player(7275, "אלאן לואיס", 30, 2),
    player(7597, "אלאן אליאס", 30, 2),
    player(200, "אולי ווטקינס", 11, 4),
    player(300, "שחקן לא קיים", 50, 3),
]
PORTRAIT = {
    1440: {"uefa_player_id": "250076574", "confidence": "name_and_stats"},
    4467: {"uefa_player_id": "250187215", "confidence": "name_and_stats"},  # a Fantasy id that is not the official id
    200: {"uefa_player_id": "250150887", "confidence": "name_and_stats"},  # Ollie Watkins: not registered
}


def run(priority=None):
    return {d.player_id: d for d in decide(PLAYERS, TEAMS, OFFICIAL, S365, PORTRAIT, priority)}


class LatinTest(unittest.TestCase):
    def test_tiers(self):
        self.assertEqual(latin_tier("Diatta Alassane", "Alassane Diatta"), "exact")
        self.assertEqual(latin_tier("Mika Marmol", "Mika Mármol"), "exact")
        self.assertEqual(latin_tier("Diego Calai", "Diego Callai"), "close")
        self.assertEqual(latin_tier("Jens Hauge", "Jens Petter Hauge"), "contained")
        self.assertEqual(latin_tier("Gabri Veiga", "Gabriel Veiga"), "variant")
        self.assertEqual(latin_tier("Alisson", "Alisson Becker"), "one_word")
        self.assertIsNone(latin_tier("Arda Yilmaz", "Jankat Yilmaz"))  # shared surname only

    def test_official_name_cleanup(self):
        self.assertEqual(clean_official_name("Lautaro Martínez L."), "Lautaro Martínez")
        self.assertEqual(clean_official_name("Jude Bellingham Ju. Bellingham"), "Jude Bellingham")


class LinkTest(unittest.TestCase):
    def test_shirt_number_settles_two_identical_short_names(self):
        links, rejected = link_sport5_to_365(PLAYERS, S365)
        self.assertEqual(links[1523].s365_id, 4)
        self.assertIn(1507, rejected)  # the other "פפה" (#3) is not Pepê (#11)

    def test_spelling_variant_links_with_medium_level(self):
        links, _ = link_sport5_to_365(PLAYERS, S365)
        self.assertEqual((links[4467].s365_id, links[4467].level), (2, "medium"))
        self.assertEqual((links[1440].level, links[1440].shirt_agrees), ("high", False))


class DecideTest(unittest.TestCase):
    def test_uefa_id_on_official_list_keeps(self):
        d = run()[1440]
        self.assertEqual((d.decision, d.method, d.confidence, d.official_list), ("KEEP", "uefa_id", "high", "A"))

    def test_fantasy_id_mismatch_is_resolved_by_the_bridge(self):
        d = run()[4467]
        self.assertEqual((d.decision, d.method, d.uefa_id), ("KEEP", "english_bridge", "250134063"))

    def test_list_b_counts_like_list_a(self):
        d = run()[7327]
        self.assertEqual((d.decision, d.official_list, d.method), ("KEEP", "B", "hebrew_name"))

    def test_duplicate_records_keep_one(self):
        res = run({4821: (False, True, 0, True), 3194: (False, False, 0, True)})
        self.assertEqual(res[4821].decision, "KEEP")  # the record with match history is the keeper
        self.assertEqual((res[3194].decision, res[3194].reason, res[3194].duplicate_of), ("DELETE_CANDIDATE", "duplicate_record", 4821))

    def test_different_names_on_one_official_player_conflict(self):
        res = run()
        self.assertEqual({res[7275].reason, res[7597].reason}, {"conflicting_evidence"})

    def test_confirmed_not_registered(self):
        d = run()[938]
        self.assertEqual((d.decision, d.reason), ("DELETE_CANDIDATE", "confirmed_not_registered"))

    def test_hebrew_lookalike_never_keeps_a_known_identity(self):
        d = run()[200]
        self.assertEqual(d.decision, "DELETE_CANDIDATE")  # "אולי ווטקינס" must not become "Clay Atkins"
        self.assertNotEqual(d.uefa_id, "250224000")

    def test_unknown_player_is_unresolved(self):
        res = run()
        self.assertEqual((res[300].reason, res[1507].reason), ("unresolved_identity", "unresolved_identity"))

    def test_deterministic(self):
        a = [vars(d) for d in decide(PLAYERS, TEAMS, OFFICIAL, S365, PORTRAIT)]
        b = [vars(d) for d in decide(list(reversed(PLAYERS)), TEAMS, OFFICIAL, S365, PORTRAIT)]
        self.assertEqual(a, b)


class LoadTest(unittest.TestCase):
    def test_snapshots_load_and_clubs_map(self):
        snap = {"squads": {"50051": {"sport5_team_id": CLUB, "club": "Real Madrid", "url": URL,
                                     "players": [{"uefa_id": "1", "name": "Lautaro Martínez L.", "list": "B"}]}}}
        self.assertEqual(load_official(snap)["1"].name, "Lautaro Martínez")
        he = {"squads": {"131": {"club": "ריאל מדריד", "athletes": [
            {"id": 9, "name": "טיבו קורטואה", "position_id": 1, "jersey": 1}, {"id": 8, "name": "מאמן", "position_id": 0, "jersey": None}]}}}
        en = {"squads": {"131": {"athletes": [{"id": 9, "name_en": "Thibaut Courtois", "position_id": 1, "jersey": 1},
                                              {"id": 8, "name_en": "Coach", "position_id": 0, "jersey": None}]}}}
        self.assertEqual(list(load_365(he, en, TEAMS).values()), [S365Player(9, "טיבו קורטואה", "Thibaut Courtois", CLUB, 1, 1)])
        with self.assertRaises(ValueError):
            map_clubs({"x": "קבוצה אחרת"}, TEAMS)


if __name__ == "__main__":
    unittest.main()
