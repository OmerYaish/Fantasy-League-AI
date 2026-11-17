import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from pymongo.errors import DuplicateKeyError

from app import cli
from app.ingestion import uefa_clubs
from app.ingestion.uefa import UefaSnapshotError, load_snapshot, match_team, match_teams, normalize, parse_snapshot
from app.ingestion.uefa_clubs import TeamIdentity
from app.repositories.fantasy import FantasyRepository
from app.services.uefa_sync import COLLECTION, UefaSyncError, sync_uefa, validate
from tests.db.fake_mongo import FakeDatabase

T1 = datetime(2026, 11, 4, 16, 0, tzinfo=UTC)
T2 = datetime(2026, 11, 5, 16, 0, tzinfo=UTC)


def club(uefa_id, name, country, tcc, position=1, ac="10.000", own_sum=True):
    return {"uefa_club_id": uefa_id, "position": position, "name": name, "country": country,
            "ten_year_coefficient": tcc, "association_coefficient": ac, "equals_ten_season_sum": own_sum}


def snapshot_data(clubs=None, **overrides):
    data = {
        "coefficient_type": "UEFA men's club ten-season coefficient",
        "ranking_year": 2027,
        "seasons_covered": "2017/18-2026/27",
        "source_url": "https://www.uefa.com/nationalassociations/uefarankings/tenyears/?year=2027",
        "page_last_updated": "03/11/2026 23:55",
        "retrieved_at": "2026-11-04T16:30:59+00:00",
        "clubs": clubs if clubs is not None else [
            club(50037, "Bayern München", "Germany", "271.500"),
            club(59333, "Bodø/Glimt", "Norway", "75.000", position=53),
            club(52319, "Viking", "Norway", "13.532", position=233, ac="13.532", own_sum=False),
            club(52692, "Fenerbahçe", "Türkiye", "75.250", position=52),
            club(50124, "Atleti", "Spain", "199.750", position=8),
        ],
    }
    data.update(overrides)
    return data


TEAMS = {
    156: "באיירן מינכן",
    248: "בודה/גלימט",
    293: "ויקינג",
    288: "פנרבחצ`ה",
    145: "אתלטיקו מדריד",
}


class SnapshotParsingTest(unittest.TestCase):
    def test_parses_numbers_and_metadata(self):
        snap = parse_snapshot(snapshot_data())
        self.assertEqual((snap.ranking_year, snap.seasons_covered), (2027, "2017/18-2026/27"))
        bayern = snap.clubs[0]
        self.assertEqual((bayern.uefa_club_id, bayern.ten_year_coefficient, bayern.association_coefficient), (50037, 271.5, 10.0))
        self.assertEqual(snap.retrieved_at, datetime(2026, 11, 4, 16, 30, 59, tzinfo=UTC))

    def test_rejects_five_year_coefficients(self):
        with self.assertRaisesRegex(UefaSnapshotError, "invalid UEFA snapshot"):
            parse_snapshot(snapshot_data(coefficient_type="UEFA men's club coefficient (five seasons)"))

    def test_rejects_missing_or_non_numeric_coefficient(self):
        for bad in ("-", "", "n/a"):
            with self.subTest(bad=bad), self.assertRaises(UefaSnapshotError):
                parse_snapshot(snapshot_data([club(1, "X", "Spain", bad)]))

    def test_rejects_duplicates_and_empty(self):
        with self.assertRaisesRegex(UefaSnapshotError, "duplicate"):
            parse_snapshot(snapshot_data([club(1, "X", "Spain", "1.0"), club(1, "Y", "Spain", "2.0")]))
        with self.assertRaisesRegex(UefaSnapshotError, "no clubs"):
            parse_snapshot(snapshot_data([]))

    def test_load_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(UefaSnapshotError, "not found"):
                load_snapshot(Path(tmp) / "missing.json")
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            with self.assertRaisesRegex(UefaSnapshotError, "not valid JSON"):
                load_snapshot(bad)


class MatchingTest(unittest.TestCase):
    def setUp(self):
        self.snap = parse_snapshot(snapshot_data())

    def test_normalization(self):
        self.assertEqual(normalize("Bodø/Glimt"), "bodo glimt")
        self.assertEqual(normalize("Fenerbahçe"), "fenerbahce")
        self.assertEqual(normalize("S. Bratislava"), "s bratislava")
        self.assertEqual(normalize("Türkiye"), "turkiye")
        self.assertEqual(normalize("Atlético de Madrid"), "atletico de madrid")

    def test_matches_by_alias_and_country(self):
        results = {m.sport5_team_id: m for m in match_teams(TEAMS, self.snap)}
        self.assertEqual({k: m.status for k, m in results.items()}, dict.fromkeys(TEAMS, "matched"))
        self.assertEqual(results[145].club.name, "Atleti")  # matched through the "Atleti" alias
        self.assertEqual(results[248].club.ten_year_coefficient, 75.0)

    def test_same_name_in_another_country_does_not_match(self):
        snap = parse_snapshot(snapshot_data([club(1, "Viking", "Sweden", "10.0")]))
        self.assertEqual(match_team(293, TEAMS[293], snap).status, "unmatched")

    def test_missing_club_is_unmatched(self):
        snap = parse_snapshot(snapshot_data([club(50037, "Bayern München", "Germany", "271.5")]))
        result = match_team(293, TEAMS[293], snap)
        self.assertEqual((result.status, result.club), ("unmatched", None))

    def test_two_candidates_in_one_country_are_ambiguous(self):
        snap = parse_snapshot(snapshot_data([club(1, "Viking", "Norway", "13.5"), club(2, "Viking", "Norway", "9.0")]))
        result = match_team(293, TEAMS[293], snap)
        self.assertEqual((result.status, result.candidates), ("ambiguous", (1, 2)))

    def test_unknown_team_or_changed_sport5_name(self):
        self.assertEqual(match_team(999, "קבוצה", self.snap).status, "unknown_team")
        self.assertEqual(match_team(156, "שם אחר", self.snap).status, "unknown_team")

    def test_one_uefa_club_for_two_sport5_teams_is_ambiguous(self):
        identities = {**uefa_clubs.SPORT5_TEAM_IDENTITIES, 999: TeamIdentity("כפיל", "Norway", ("Viking",))}
        with mock.patch.dict("app.ingestion.uefa.SPORT5_TEAM_IDENTITIES", identities):
            results = {m.sport5_team_id: m for m in match_teams({293: TEAMS[293], 999: "כפיל"}, self.snap)}
        self.assertEqual({k: m.status for k, m in results.items()}, {293: "ambiguous", 999: "ambiguous"})
        self.assertIsNone(results[293].club)


class UefaSyncTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        self.repo = FantasyRepository(self.db)
        self.snap = parse_snapshot(snapshot_data())

    def run_sync(self, teams=TEAMS, repo="default", synced_at=T1):
        return asyncio.run(sync_uefa(self.snap, teams, 12, self.repo if repo == "default" else repo, synced_at))

    def test_upserts_one_document_per_team(self):
        summary = self.run_sync()
        docs = {d["sport5_team_id"]: d for d in self.db[COLLECTION].docs}
        self.assertEqual(len(docs), 5)
        bayern = docs[156]
        self.assertEqual((bayern["uefa_club_id"], bayern["ten_year_coefficient"], bayern["ranking_year"]), (50037, 271.5, 2027))
        self.assertEqual(bayern["source_url"], self.snap.source_url)
        self.assertEqual(bayern["retrieved_at"], datetime(2026, 11, 4, 16, 30, 59))
        self.assertEqual((docs[293]["association_floor_applied"], docs[248]["association_floor_applied"]), (True, False))
        self.assertEqual(summary.written.inserted, 5)
        self.assertIn("coefficient coverage  5/5", summary.format())

    def test_unmatched_team_is_stored_as_unavailable(self):
        self.run_sync({**TEAMS, 999: "קבוצה"})
        doc = next(d for d in self.db[COLLECTION].docs if d["sport5_team_id"] == 999)
        self.assertEqual((doc["match_status"], doc["ten_year_coefficient"], doc["uefa_club_id"]), ("unknown_team", None, None))

    def test_idempotent(self):
        self.run_sync(synced_at=T1)
        summary = self.run_sync(synced_at=T2)
        self.assertEqual(len(self.db[COLLECTION].docs), 5)
        self.assertEqual((summary.written.inserted, summary.written.updated), (0, 5))

    def test_unique_key_rejects_duplicates(self):
        self.run_sync()
        with self.assertRaises(DuplicateKeyError):
            asyncio.run(self.db[COLLECTION].insert_one({"ranking_year": 2027, "sport5_team_id": 156}))

    def test_only_its_own_collection_is_written(self):
        self.run_sync()
        self.assertEqual({name for name, c in self.db._collections.items() if c.docs}, {COLLECTION})

    def test_dry_run_writes_nothing(self):
        summary = self.run_sync(repo=None)
        self.assertTrue(summary.dry_run)
        self.assertEqual(self.db.snapshot(), {})

    def test_duplicate_mapping_is_rejected_before_writing(self):
        matches = match_teams(TEAMS, self.snap)
        matches[1].club = matches[0].club  # simulate two teams resolving to one club
        with self.assertRaisesRegex(UefaSyncError, "several Sport5 teams"):
            validate(matches)


class CliTest(unittest.TestCase):
    def test_missing_snapshot_aborts_without_network_or_writes(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch("app.cli.Sport5Client.get_leagues") as leagues:
            code = cli.main(["sync-uefa", "--dry-run", "--snapshot", "does-not-exist.json"])
        self.assertEqual(code, 1)
        self.assertIn("snapshot not found", err.getvalue())
        leagues.assert_not_called()


if __name__ == "__main__":
    unittest.main()
