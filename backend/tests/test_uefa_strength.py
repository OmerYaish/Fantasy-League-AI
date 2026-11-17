"""Historical UEFA rankings with season columns, Sport5 identities and leak-free pre-season strength."""
import asyncio
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from app.ingestion import uefa_clubs
from app.ingestion.uefa import UefaSnapshotError, parse_snapshot, season_label
from app.ingestion.uefa_clubs import TeamIdentity
from app.repositories.fantasy import FantasyRepository
from app.services.uefa_strength import (
    RANKINGS_COLLECTION,
    SNAPSHOTS_COLLECTION,
    STRENGTH_COLLECTION,
    LoadedSnapshot,
    SeasonTeams,
    UefaStrengthError,
    build_preseason_strength,
    load_ranking_snapshots,
    sync_uefa_history,
    weighted_strength,
)
from tests.db.fake_mongo import FakeDatabase

T1 = datetime(2026, 11, 17, 12, tzinfo=UTC)
FINAL_UPDATE = {2023: "31/03/2024 08:02", 2024: "09/11/2024 13:08", 2025: "30/06/2025 08:27", 2026: "03/07/2026 17:22"}
IN_SEASON_2027 = "05/11/2026 23:57"

# Sport5 teams used below (real ids and names from uefa_clubs).
BAYERN, BODO, COMO, SLOVAN_OLD, SLOVAN_NEW = 156, 248, 292, 215, 294


def club(uefa_id, name, country, seasons, ac=10.0, bonus=0.0, floor=False):
    """`seasons`: ten values oldest first (None = "-")."""
    own = round(sum(v or 0 for v in seasons), 3)
    total = own + bonus
    return {"uefa_club_id": uefa_id, "position": 1, "name": name, "country": country,
            "ten_year_coefficient": ac if floor else total, "ten_season_points_total": total,
            "association_coefficient": ac, "season_points": seasons}


def snapshot(year, clubs, updated=None):
    columns = [season_label(y) for y in range(year - 10, year)]
    return {
        "coefficient_type": "UEFA men's club ten-season coefficient",
        "ranking_year": year,
        "seasons_covered": f"{columns[0]}-{columns[-1]}",
        "season_columns": columns,
        "source_url": f"https://www.uefa.com/nationalassociations/uefarankings/tenyears/?year={year}",
        "page_last_updated": updated or FINAL_UPDATE.get(year, IN_SEASON_2027),
        "retrieved_at": "2026-11-17T12:00:00+00:00",
        "clubs": [{**c, "season_points": dict(zip(columns, c["season_points"]))} for c in clubs],
    }


def ten(*last):
    """Ten season values ending with `last` (most recent last), zero before."""
    return [0.0] * (10 - len(last)) + list(last)


def loaded(data) -> LoadedSnapshot:
    return LoadedSnapshot(parse_snapshot(data), f"r{data['ranking_year']}.json", f"sha{data['ranking_year']}")


def rankings(*years, extra=None):
    """Bayern and Bodø in every ranking; Bodø's last three seasons are 30, 20, 10 (oldest first: 10, 20, 30)."""
    out = {}
    for y in years:
        clubs = [club(50037, "Bayern München", "Germany", ten(20, 25, float(y - 2000))),
                 club(59333, "Bodø/Glimt", "Norway", ten(None, 10, 20, 30)),
                 club(52798, "Slovan Bratislava", "Slovakia", ten(4, 5, 6))]
        clubs += (extra or {}).get(y, [])
        out[y] = loaded(snapshot(y, clubs))
    return out


def season(sid, start, *team_ids):
    return SeasonTeams(sid, start, {t: uefa_clubs.SPORT5_TEAM_IDENTITIES[t].sport5_name for t in team_ids})


class SnapshotColumnsTest(unittest.TestCase):
    def test_season_columns_and_points_parse(self):
        s = parse_snapshot(snapshot(2025, [club(1, "X", "Spain", ten(None, 2.5, 3))]))
        c = s.clubs[0]
        self.assertEqual(s.season_columns[-1], "2024/25")
        self.assertEqual((c.season_points["2023/24"], c.season_points["2022/23"], c.ten_season_sum), (2.5, None, 5.5))
        self.assertTrue(c.equals_ten_season_sum)

    def test_columns_must_be_the_ten_seasons_before_the_ranking_year(self):
        data = snapshot(2025, [club(1, "X", "Spain", ten(1))])
        data["season_columns"] = data["season_columns"][1:] + ["2025/26"]
        with self.assertRaisesRegex(UefaSnapshotError, "not the ten seasons"):
            parse_snapshot(data)

    def test_association_floor_is_detected_and_other_values_rejected(self):
        s = parse_snapshot(snapshot(2025, [club(1, "X", "England", ten(8), ac=41.131, floor=True)]))
        self.assertFalse(s.clubs[0].equals_ten_season_sum)
        bad = snapshot(2025, [club(1, "X", "England", ten(8))])
        bad["clubs"][0]["ten_year_coefficient"] = 30.0  # neither its total nor the association value
        with self.assertRaisesRegex(UefaSnapshotError, "neither its own total"):
            parse_snapshot(bad)

    def test_title_bonus_is_kept_separately_and_a_short_total_is_rejected(self):
        s = parse_snapshot(snapshot(2023, [club(50051, "Real Madrid", "Spain", ten(29, 34), bonus=98.0)]))
        self.assertEqual((s.clubs[0].ten_season_sum, s.clubs[0].title_bonus_points, s.clubs[0].ten_year_coefficient), (63.0, 98.0, 161.0))
        short = snapshot(2025, [club(1, "X", "Spain", ten(10))])
        short["clubs"][0]["ten_season_points_total"] = short["clubs"][0]["ten_year_coefficient"] = 5.0
        with self.assertRaisesRegex(UefaSnapshotError, "above UEFA's total"):
            parse_snapshot(short)

    def test_finality_follows_the_page_update_date(self):
        self.assertTrue(parse_snapshot(snapshot(2026, [club(1, "X", "Spain", ten(1))])).is_final)
        self.assertFalse(parse_snapshot(snapshot(2027, [club(1, "X", "Spain", ten(1))])).is_final)
        self.assertFalse(parse_snapshot(snapshot(2026, [club(1, "X", "Spain", ten(1))], updated="12/05/2026 10:00")).is_final)


class WeightedStrengthTest(unittest.TestCase):
    def test_fifty_thirty_twenty_over_the_last_three_completed_seasons(self):
        points = dict(zip([season_label(y) for y in range(2015, 2025)], ten(None, 10, 20, 30)))
        value, used = weighted_strength(points, 2025)
        self.assertEqual(value, 0.5 * 30 + 0.3 * 20 + 0.2 * 10)  # 23.0
        self.assertEqual([u["season"] for u in used], ["2024/25", "2023/24", "2022/23"])

    def test_no_participation_counts_as_zero(self):
        points = dict(zip([season_label(y) for y in range(2015, 2025)], ten(None, None, 12)))
        value, used = weighted_strength(points, 2025)
        self.assertEqual((value, [u["participated"] for u in used]), (6.0, [True, False, False]))


class PreseasonStrengthTest(unittest.TestCase):
    def docs(self, build):
        return {(d["sport5_season_id"], d["sport5_team_id"]): d for d in build.docs}

    def test_each_season_uses_only_its_own_final_ranking(self):
        build = build_preseason_strength(rankings(2025, 2026, 2027), [season(8, 2025, BAYERN, BODO), season(12, 2026, BAYERN, BODO)])
        docs = self.docs(build)
        self.assertEqual(build.problems, [])
        self.assertEqual({k: d["ranking_year"] for k, d in docs.items()}, {(8, BAYERN): 2025, (8, BODO): 2025, (12, BAYERN): 2026, (12, BODO): 2026})
        bodo = docs[(12, BODO)]
        self.assertEqual((bodo["weighted_strength"], bodo["seasons_participated_last3"]), (23.0, 3))
        self.assertEqual(bodo["official_ten_year_coefficient"], 60.0)  # official value kept separately
        self.assertEqual(docs[(12, BAYERN)]["weighted_seasons"][0], {"season": "2025/26", "weight": 0.5, "points": 26.0, "participated": True})

    def test_in_season_ranking_is_never_used(self):
        # Only the in-season 2027 ranking exists for 2026/27's successor and for 2026/27 itself nothing final:
        build = build_preseason_strength(rankings(2027), [season(12, 2026, BAYERN)])
        self.assertEqual(build.docs, [])
        self.assertIn("no ranking 2026 captured", build.unavailable[0])
        not_final = {2026: loaded(snapshot(2026, [club(50037, "Bayern München", "Germany", ten(1))], updated="01/05/2026 10:00"))}
        with self.assertRaisesRegex(UefaStrengthError, "not final"):
            build_preseason_strength(not_final, [season(12, 2026, BAYERN)])

    def test_future_rankings_do_not_change_earlier_values(self):
        seasons = [season(8, 2025, BAYERN, BODO)]
        alone = build_preseason_strength(rankings(2025), seasons).docs
        with_future = build_preseason_strength(rankings(2025, 2026, 2027), seasons).docs
        self.assertEqual(alone, with_future)
        for d in with_future:
            self.assertTrue(all(u["season"] < "2025/26" for u in d["weighted_seasons"]))
            self.assertNotIn("2025/26", d["season_points"])

    def test_club_absent_from_its_ranking_has_zero_strength_and_no_official_value(self):
        extra = {2026: [club(79946, "Como", "Italy", ten(3))]}  # Como appears only in a later ranking
        build = build_preseason_strength(rankings(2025, 2026, extra=extra), [season(8, 2025, BAYERN), season(12, 2026, COMO)])
        como = self.docs(build)[(12, COMO)]
        self.assertEqual(build.problems, [])
        self.assertEqual((como["ranking_presence"], como["weighted_strength"], como["official_ten_year_coefficient"]),
                         ("ranked", 1.5, 3.0))
        build = build_preseason_strength(rankings(2025, 2026, extra={2025: [club(79946, "Como", "Italy", ten(3))]}),
                                         [season(12, 2026, COMO)])
        como = self.docs(build)[(12, COMO)]
        self.assertEqual((como["ranking_presence"], como["weighted_strength"], como["official_ten_year_coefficient"], como["uefa_club_id"]),
                         ("absent_from_ranking", 0.0, None, 79946))

    def test_team_in_no_ranking_is_reported_not_guessed(self):
        build = build_preseason_strength(rankings(2026), [season(12, 2026, BAYERN, COMO)])
        self.assertIn("teams found in no ranking: [292]", build.problems)
        with self.assertRaisesRegex(UefaStrengthError, "found in no ranking"):
            asyncio.run(sync_uefa_history(rankings(2026), [season(12, 2026, COMO)], None, T1))

    def test_declared_duplicate_sport5_ids_share_a_club_but_undeclared_ones_do_not(self):
        seasons = [season(5, 2025, SLOVAN_OLD), season(12, 2026, SLOVAN_NEW)]
        build = build_preseason_strength(rankings(2025, 2026), seasons)
        docs = self.docs(build)
        self.assertEqual(build.problems, [])
        self.assertEqual((docs[(5, SLOVAN_OLD)]["uefa_club_id"], docs[(5, SLOVAN_OLD)]["canonical_sport5_team_id"]), (52798, SLOVAN_NEW))
        with mock.patch.dict("app.services.uefa_strength.SPORT5_SAME_CLUB", {}, clear=True):
            build = build_preseason_strength(rankings(2025, 2026), seasons)
        self.assertTrue(any("not declared as the same club" in p for p in build.problems))

    def test_ambiguous_names_are_reported(self):
        extra = {2026: [club(1, "Bodø/Glimt", "Norway", ten(1))]}  # a second club with the same name
        build = build_preseason_strength(rankings(2026, extra=extra), [season(12, 2026, BODO)])
        self.assertTrue(any("ambiguous" in p for p in build.problems))
        self.assertEqual(build.docs, [])

    def test_team_matching_different_clubs_across_rankings_is_reported(self):
        identities = {**uefa_clubs.SPORT5_TEAM_IDENTITIES, BODO: TeamIdentity("בודה/גלימט", "Norway", ("Bodø/Glimt", "Glimt"))}
        r = rankings(2025)
        r[2026] = loaded(snapshot(2026, [club(99, "Glimt", "Norway", ten(1))]))
        with mock.patch.dict("app.ingestion.uefa.SPORT5_TEAM_IDENTITIES", identities):
            build = build_preseason_strength(r, [season(12, 2026, BODO)])
        self.assertTrue(any("different UEFA clubs" in p for p in build.problems))


class SnapshotFilesTest(unittest.TestCase):
    def test_only_season_column_snapshots_are_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "ten_year_club_coefficients_2026_seasons.json").write_text(json.dumps(snapshot(2026, [club(1, "X", "Spain", ten(1))])), encoding="utf-8")
            legacy = snapshot(2027, [club(1, "X", "Spain", ten(1))])
            Path(tmp, "ten_year_club_coefficients_2027.json").write_text(json.dumps(legacy), encoding="utf-8")  # legacy name: ignored
            loaded_ = load_ranking_snapshots(Path(tmp))
        self.assertEqual(list(loaded_), [2026])
        self.assertEqual(len(loaded_[2026].sha256), 64)

    def test_snapshot_without_season_columns_is_refused(self):
        data = snapshot(2026, [club(1, "X", "Spain", ten(1))])
        del data["season_columns"]
        for c in data["clubs"]:
            del c["season_points"]
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "x_seasons.json").write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(UefaStrengthError, "no season columns"):
                load_ranking_snapshots(Path(tmp))


class UefaHistorySyncTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        self.db["uefa_club_coefficients"].docs.append({"_id": 1, "ranking_year": 2027, "sport5_team_id": BAYERN, "ten_year_coefficient": 1.0})
        self.seasons = [season(8, 2025, BAYERN, BODO), season(12, 2026, BAYERN, BODO)]

    def run_sync(self, synced_at=T1):
        return asyncio.run(sync_uefa_history(rankings(2025, 2026, 2027), self.seasons, FantasyRepository(self.db), synced_at))

    def test_writes_rankings_and_strength_only(self):
        before = [dict(d) for d in self.db["uefa_club_coefficients"].docs]
        summary = self.run_sync()
        self.assertEqual(len(self.db[SNAPSHOTS_COLLECTION].docs), 3)
        self.assertEqual(len(self.db[RANKINGS_COLLECTION].docs), 9)
        self.assertEqual(len(self.db[STRENGTH_COLLECTION].docs), 4)
        self.assertEqual([dict(d) for d in self.db["uefa_club_coefficients"].docs], before)  # legacy collection untouched
        in_season = next(d for d in self.db[SNAPSHOTS_COLLECTION].docs if d["ranking_year"] == 2027)
        self.assertFalse(in_season["is_final"])
        self.assertNotIn(2027, {d["ranking_year"] for d in self.db[STRENGTH_COLLECTION].docs})
        self.assertIn("IN-SEASON (never used pre-season)", summary.format())
        doc = self.db[STRENGTH_COLLECTION].docs[0]
        for key in ("snapshot_sha256", "source_url", "retrieved_at", "as_of", "identity_version", "feature_version", "weighted_formula"):
            self.assertIsNotNone(doc[key], key)

    def test_idempotent(self):
        self.run_sync()
        counts = {c: len(self.db[c].docs) for c in (SNAPSHOTS_COLLECTION, RANKINGS_COLLECTION, STRENGTH_COLLECTION)}
        summary = self.run_sync(synced_at=datetime(2026, 11, 18, tzinfo=UTC))
        self.assertEqual({c: len(self.db[c].docs) for c in counts}, counts)
        self.assertTrue(all(w.inserted == 0 for w in summary.written.values()))

    def test_dry_run_writes_nothing(self):
        before = self.db.snapshot()
        summary = asyncio.run(sync_uefa_history(rankings(2025, 2026), self.seasons, None, T1))
        self.assertTrue(summary.dry_run)
        self.assertEqual(self.db.snapshot(), before)


class IdentityTableTest(unittest.TestCase):
    def test_identities_are_unique_and_duplicates_declared(self):
        ids = uefa_clubs.SPORT5_TEAM_IDENTITIES
        self.assertEqual(len(ids), 72)
        keys = {}
        for team_id, identity in ids.items():
            key = (identity.country, identity.names[0])
            canonical = uefa_clubs.SPORT5_SAME_CLUB.get(team_id, team_id)
            self.assertEqual(keys.setdefault(key, canonical), canonical, f"{team_id} duplicates {key}")
        for alias, canonical in uefa_clubs.SPORT5_SAME_CLUB.items():
            self.assertIn(alias, ids)
            self.assertIn(canonical, ids)


if __name__ == "__main__":
    unittest.main()
