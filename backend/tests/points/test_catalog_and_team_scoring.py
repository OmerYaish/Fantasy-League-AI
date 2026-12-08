"""Pure logic: Sport5 stat catalog, official records, finality, and user-team scoring (Step 17E.2)."""
import json
import unittest
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.ingestion.schemas import RawPlayer
from app.models.fantasy import Fixture
from app.services import stat_catalog as cat
from app.services.official_points import compare, finalize, from_bulk, from_detail, round_status
from app.services.team_scoring import PlayerInput, score
from tests.points.sport5_fakes import detail, played, raw_player, sheet, stats, total, unused
from tests.teams.data import squad

IL = ZoneInfo("Asia/Jerusalem")
SQUAD = squad()  # GK 1 | DEF 10 11 12 13 | MID 20 21 22 23 | FWD 30 31; bench GK 2, DEF 14, MID 24, FWD 32; C 30, VC 20
ALL = [1, 10, 11, 12, 13, 20, 21, 22, 23, 30, 31, 2, 14, 24, 32]


def fx(fid, rid, start, end=None, finished=True, a=1, b=2, skip=None):
    return Fixture(id=fid, round_id=rid, team_a_id=a, team_b_id=b, kickoff=start, ended_at=end, status_code=6 if finished else 1,
                   is_finished=finished, team_a_goals=None, team_b_goals=None, team_a_shootout_goals=None,
                   team_b_shootout_goals=None, skip_points_calculation=skip)


class StatCatalogTest(unittest.TestCase):
    def test_counts_are_kept_as_numbers_with_sport5_category_points(self):
        native = played(90, Goals=(2, 9), Assists=(2, 6), YellowCards=(1, -1))  # a brace (+1 bonus in Sport5's 9)
        norm = cat.normalize(native)
        self.assertEqual((norm["goals"]["count"], norm["goals"]["points"]), (2, 9))
        self.assertEqual((norm["assists"]["count"], norm["yellow_cards"]["count"], norm["minutes_played"]["count"]), (2, 1, 90))
        self.assertEqual(norm["red_cards"]["count"], 0)  # a real zero
        self.assertEqual(cat.category_points_sum(native), 2 + 9 + 6 - 1)

    def test_red_cards_and_goalkeeper_categories(self):
        native = played(90, RedCards=(1, -3), PenaltiesStopped=(1, 4), GoalsAbsorbed=(2, -1), CleanGames=(0, 0))
        rows = {r["key"]: r for r in cat.display(native, "GK")}
        self.assertEqual((rows["red_cards"]["count"], rows["red_cards"]["official_points"]), (1, -3))
        self.assertEqual((rows["penalties_saved"]["count"], rows["goals_conceded"]["count"]), (1, 2))
        self.assertTrue(rows["penalties_saved"]["applies_to_position"])
        self.assertFalse({r["key"]: r for r in cat.display(native, "FWD")}["penalties_saved"]["applies_to_position"])
        self.assertEqual(rows["goals_conceded"]["label"], "ספיגות")

    def test_missing_zero_and_unknown_counts_stay_distinct(self):
        native = {"MinutesPlayed": {"Count": 0, "Points": 0}, "Goals": {"Count": None, "Points": None}}
        rows = {r["key"]: r for r in cat.display(native, "MID")}
        self.assertEqual((rows["minutes_played"]["available"], rows["minutes_played"]["count"]), (True, 0))  # zero
        self.assertEqual((rows["goals"]["available"], rows["goals"]["count"]), (True, None))  # sent, value unknown
        self.assertEqual((rows["assists"]["available"], rows["assists"]["count"]), (False, None))  # not sent at all
        self.assertIsNone(cat.category_points_sum(native))  # an unknown category value: no sum is implied
        self.assertEqual(cat.display(None, "MID")[0]["available"], False)

    def test_unknown_sport5_categories_are_kept(self):
        native = played(90, **{"Saves": (5, 1)})
        self.assertEqual(cat.unknown_categories(native), ["Saves"])
        self.assertEqual(cat.normalize(native)["sport5:Saves"], {"native": "Saves", "count": 5, "points": 1})
        last = cat.display(native, "GK")[-1]
        self.assertEqual((last["key"], last["label"], last["count"]), ("sport5:Saves", None, 5))

    def test_normalized_view_matches_the_raw_statistics(self):
        native = played(77, started=False, Goals=(1, 5), YellowCards=(1, -1))
        norm = cat.normalize(native)
        self.assertEqual(len(norm), len(native))
        for item in norm.values():
            raw = native[item["native"]]
            self.assertEqual((item["count"], item["points"]), (raw["Count"], raw["Points"]))

    def test_participation_follows_sport5s_rule(self):
        self.assertEqual(cat.participation_from_stats(played(1, started=False)), "played")
        self.assertEqual(cat.participation_from_stats(played(90)), "played")
        self.assertEqual(cat.participation_from_stats(unused()), "did_not_play")
        self.assertEqual(cat.participation_from_stats({"Goals": {"Count": 0, "Points": 0}}), "no_data")
        self.assertEqual(cat.participation_from_stats(None), "no_data")


class OfficialRecordTest(unittest.TestCase):
    """Player 9 (team 1) in round 801: one match, team 1 v team 2."""
    k = datetime(2026, 9, 16, 19, 45, tzinfo=IL)
    end = datetime(2026, 9, 16, 21, 40, tzinfo=IL)
    before = datetime(2026, 9, 17, 15, 59, tzinfo=IL)  # before 16:00 the next day
    after = datetime(2026, 9, 17, 16, 0, tzinfo=IL)

    def status(self, composition=None, finished=True, with_sheet=True):
        comp = composition if composition is not None else sheet([9, 3], [5, 6], a_bench=[4]) if with_sheet else None
        return round_status(801, [fx(1, 801, self.k, self.end if finished else None, finished=finished)], {1: comp})

    def bulk(self, last, status=None, at=None, pid=9):
        return from_bulk(77, status or self.status(), RawPlayer.model_validate(raw_player(pid, 1, "MID", last)), "MID",
                         at or self.before)

    def test_bulk_row_for_the_round(self):
        native = played(90, Goals=(2, 9))
        rec = self.bulk((801, total(native), native))
        self.assertEqual((rec.points, rec.participation, rec.evidence), (total(native), "played",
                                                                         "round_stats+match_sheet_started"))
        self.assertEqual((rec.stats_row, rec.completeness), ("present", "complete"))
        self.assertEqual(rec.native_stats["Goals"], {"Count": 2, "Points": 9})  # lossless

    def test_played_with_zero_points_is_not_did_not_play(self):
        native = played(70, GoalsAbsorbed=(3, -2))
        self.assertEqual(total(native), 0)
        rec = self.bulk((801, 0, native))
        self.assertEqual((rec.points, rec.participation, rec.completeness), (0, "played", "complete"))

    def test_unused_bench_player_did_not_play_with_a_zero_row(self):
        rec = self.bulk((801, 0, unused()), pid=4)
        self.assertEqual((rec.points, rec.participation, rec.evidence, rec.completeness),
                         (0, "did_not_play", "round_stats+match_sheet_bench_unused", "complete"))

    def test_missing_stats_row_alone_never_means_did_not_play(self):
        no_sheet = self.status(with_sheet=False)
        for last in ((800, 3, played()), None):
            rec = self.bulk(last, no_sheet)
            self.assertEqual((rec.participation, rec.evidence, rec.stats_row, rec.points, rec.completeness),
                             ("no_data", "no_evidence", "absent", None, "no_data"), last)
        rec = self.bulk((802, 3, played()))  # the latest row is a later round: the bulk feed says nothing about 801
        self.assertEqual((rec.stats_row, rec.points), ("unknown", None))
        self.assertEqual((rec.participation, rec.completeness), ("played", "partial"))  # sheet: started, points missing

    def test_on_no_sheet_is_did_not_play_only_when_every_sheet_is_present(self):
        rec = self.bulk((800, 3, played()), pid=99)  # not in any matchday squad of a fully documented round
        self.assertEqual((rec.participation, rec.evidence, rec.completeness),
                         ("did_not_play", "not_in_any_match_squad", "complete"))
        unfinished = self.status(finished=False)
        self.assertFalse(unfinished.sheets_complete)
        self.assertEqual(self.bulk(None, unfinished, pid=99).participation, "no_data")
        half = self.status(composition={"Team1": {"Play": [9]}, "Team2": {"Play": []}})  # one club's sheet missing
        self.assertEqual((half.sheets_complete, half.missing_sheet_fixture_ids), (False, (1,)))
        self.assertEqual(self.bulk(None, half, pid=99).participation, "no_data")

    def test_substitute_who_came_on_played(self):
        status = self.status(sheet([9, 3], [5, 6], a_bench=[4], subs=[(3, 4)]))
        self.assertEqual(status.sheets[4], "substitute_in")
        rec = self.bulk((801, 1, played(10, started=False)), status, pid=4)
        self.assertEqual((rec.participation, rec.evidence), ("played", "round_stats+match_sheet_substitute_in"))

    def test_stats_that_contradict_the_sheet_give_no_data(self):
        rec = self.bulk((801, 0, unused()))  # stats say unused, the sheet says he started
        self.assertEqual((rec.participation, rec.evidence, rec.completeness), ("no_data", "conflict", "no_data"))
        self.assertTrue(rec.conflicts)

    def test_detail_uses_has_played_and_reports_conflicts(self):
        native = played(90, Assists=(1, 3))
        d = detail(9, 1, "MID", {801: (total(native), native, [(5001, True, total(native))])})
        rec = from_detail(77, self.status(), d, "MID", self.before)
        self.assertEqual((rec.participation, rec.evidence, rec.points, rec.completeness),
                         ("played", "round_stats+has_played+match_sheet_started", total(native), "complete"))
        self.assertEqual(rec.games[0]["fixture_id"], 5001)
        clash = detail(9, 1, "MID", {801: (0, unused(), [(5001, True, 0)])})
        rec = from_detail(77, self.status(with_sheet=False), clash, "MID", self.before)
        self.assertEqual((rec.participation, rec.evidence), ("no_data", "conflict"))
        self.assertTrue(rec.conflicts)
        empty = detail(9, 1, "MID", {})  # Sport5 has no row and no match for him in 801, and no sheet: unknown
        rec = from_detail(77, self.status(with_sheet=False), empty, "MID", self.before)
        self.assertEqual((rec.participation, rec.stats_row, rec.completeness), ("no_data", "absent", "no_data"))

    def test_incomplete_or_unknown_required_categories_are_not_complete(self):
        for native in ({}, played(90)):
            if native:
                native["Assists"] = {"Count": None, "Points": None}
            rec = self.bulk((801, 2, native))
            self.assertEqual(rec.completeness, "partial")
            self.assertEqual(finalize(rec, self.status()).finality, "provisional")
        native = played(90)
        native.pop("Goals")
        self.assertEqual(self.bulk((801, 2, native)).completeness, "partial")

    def test_old_empty_stats_do_not_block_richer_partial_captures(self):
        stored = {**finalize(self.bulk((801, 2, played())), self.status()).document(), "native_stats": {}}
        partial = played()
        partial.pop("Assists")
        fresh = self.bulk((801, 2, partial))
        self.assertEqual(compare(stored, fresh), "corrected")
        falsely_final = {**fresh.document(), "completeness": "complete", "finality": "final"}
        self.assertEqual(compare(falsely_final, fresh), "status_only")

    def test_match_details_without_embedded_game_use_verified_fixture_round(self):
        d = detail(9, 1, "MID", {801: (2, played(90), [(1, True, 2), (999, True, 2)])})
        for g in d.game_stats:
            g.game = None
        rec = from_detail(77, self.status(), d, "MID", self.before)
        self.assertEqual([g["fixture_id"] for g in rec.games], [1])
        self.assertEqual(rec.games[0]["native_stats"]["MinutesPlayed"]["Count"], 90)

    def test_finality_needs_a_complete_record_captured_after_16_00_the_next_day(self):
        done = [fx(1, 801, self.k, self.end), fx(2, 801, self.k, datetime(2026, 9, 16, 23, 50, tzinfo=IL))]
        status = round_status(801, done)
        self.assertEqual(status.final_after, datetime(2026, 9, 17, 16, 0, tzinfo=IL))
        self.assertEqual(status.finality(self.before, "complete"), "provisional")
        self.assertEqual(status.finality(self.after, "complete"), "final")
        self.assertEqual(status.finality(self.after, "partial"), "provisional")
        self.assertEqual(status.finality(self.after, "no_data"), "provisional")
        postponed = round_status(801, [done[0], fx(2, 801, self.k, None, finished=False)])
        self.assertEqual((postponed.complete, postponed.unfinished_fixture_ids, postponed.final_after), (False, (2,), None))
        self.assertEqual(postponed.finality(datetime(2027, 1, 1, tzinfo=IL), "complete"), "provisional")
        no_end = round_status(801, [fx(1, 801, self.k, None, finished=True)])
        self.assertEqual((no_end.complete, no_end.final_after), (True, None))
        self.assertEqual(no_end.finality(datetime(2027, 1, 1, tzinfo=IL), "complete"), "provisional")

    def test_elapsed_time_never_makes_a_stored_record_final(self):
        native = played(90)
        early = finalize(self.bulk((801, 2, native)), self.status())  # captured before the window
        self.assertEqual(early.finality, "provisional")
        stored = {**early.document(), "revision": 1}
        # Only a fresh capture after the window upgrades it; the stored document itself is never re-stamped.
        late = finalize(self.bulk((801, 2, native), at=self.after), self.status())
        self.assertEqual((late.finality, compare(stored, late)), ("final", "status_only"))
        no_data = finalize(self.bulk(None, self.status(with_sheet=False), at=self.after), self.status(with_sheet=False))
        self.assertEqual(no_data.finality, "provisional")  # nothing known is never final

    def test_corrections_and_weaker_evidence(self):
        native = played(90)
        rec = finalize(self.bulk((801, 2, native)), self.status())
        stored = {**rec.document(), "revision": 1}
        self.assertEqual((stored["completeness"], stored["stats_row"]), ("complete", "present"))
        self.assertEqual(compare(None, rec), "new")
        self.assertEqual(compare(stored, rec), "unchanged")
        corrected = finalize(self.bulk((801, 6, played(90, Goals=(1, 5)))), self.status())
        self.assertEqual(compare(stored, corrected), "corrected")
        later = finalize(self.bulk((802, 1, native)), self.status())  # partial: the bulk row moved on
        self.assertEqual(compare(stored, later), "kept_stronger")
        nothing = finalize(self.bulk(None, self.status(with_sheet=False)), self.status(with_sheet=False))
        self.assertEqual(compare(stored, nothing), "kept_stronger")


def inputs(overrides=None, finality="final"):
    """Everyone played and scored 2, except the overrides: pid -> (points, participation[, evidence])."""
    out = {pid: PlayerInput(2, "played", "round_stats", finality) for pid in ALL}
    for pid, value in (overrides or {}).items():
        if value is None:
            out.pop(pid, None)
            continue
        points, participation, *rest = value
        out[pid] = PlayerInput(points, participation, rest[0] if rest else "round_stats", finality)
    return out


class TeamScoringTest(unittest.TestCase):
    def test_starting_eleven_with_the_captain_doubled(self):
        result = score(SQUAD, inputs({30: (7, "played")}))
        self.assertEqual((result.status, result.total, result.effective_captain_id, result.captain_bonus), ("final", 10 * 2 + 14, 30, 7))
        self.assertEqual(result.substitutions, [])
        bench = [ln for ln in result.lines if ln.role == "bench"]
        self.assertTrue(all(not ln.counted and ln.contribution == 0 for ln in bench))  # bench players score nothing

    def test_negative_captain_points_are_doubled(self):
        result = score(SQUAD, inputs({30: (-2, "played")}))
        captain = next(ln for ln in result.lines if ln.player_id == 30)
        self.assertEqual((captain.multiplier, captain.contribution, result.total), (2, -4, 10 * 2 - 4))

    def test_vice_captain_doubles_only_when_the_captain_did_not_play(self):
        result = score(SQUAD, inputs({30: (0, "did_not_play"), 20: (5, "played")}))
        self.assertEqual((result.effective_captain_id, result.vice_captain_activated, result.captain_bonus), (20, True, 5))
        self.assertEqual(next(ln for ln in result.lines if ln.player_id == 32).replaces, 30)  # FWD sub, not doubled
        self.assertEqual(result.total, 9 * 2 + 10 + 2)
        result = score(SQUAD, inputs({30: (0, "played"), 20: (5, "played")}))  # captain played and scored 0
        self.assertEqual((result.effective_captain_id, result.vice_captain_activated, result.total), (30, False, 9 * 2 + 0 + 5))

    def test_no_captain_bonus_when_captain_and_vice_did_not_play(self):
        result = score(SQUAD, inputs({30: (0, "did_not_play"), 20: (0, "did_not_play")}))
        self.assertEqual((result.effective_captain_id, result.captain_bonus), (None, 0))
        self.assertEqual(result.total, 9 * 2 + 2 + 2)  # both replaced by their bench players

    def test_bench_substitution_is_by_position_and_once_per_position(self):
        result = score(SQUAD, inputs({10: (0, "did_not_play"), 11: (0, "did_not_play"), 14: (6, "played")}))
        self.assertEqual(result.substitutions, [{"position": "DEF", "out": 10, "in": 14}])  # only the first DEF
        self.assertEqual(result.total, 9 * 2 + 6 + 2)
        result = score(SQUAD, inputs({31: (0, "did_not_play"), 32: (0, "did_not_play"), 24: (9, "played")}))
        self.assertEqual(result.substitutions, [])  # the MID bench player never replaces a forward
        self.assertEqual(result.total, 10 * 2 + 2)

    def test_explicit_did_not_play_without_points_is_substituted(self):
        result = score(SQUAD, inputs({12: (None, "did_not_play", "not_in_any_match_squad")}))
        self.assertEqual((result.status, result.substitutions[0]["out"]), ("final", 12))

    def test_missing_or_unknown_data_never_becomes_zero(self):
        for override in ({12: None}, {12: (None, "no_data", "no_evidence")}, {12: (None, "no_data", "conflict")},
                         {12: (None, "played")}, {12: (3, "did_not_play")}):
            result = score(SQUAD, inputs(override))
            self.assertEqual((result.status, result.total), ("incomplete", None), override)
            self.assertEqual(result.missing[0]["player_id"], 12)
        result = score(SQUAD, inputs({14: None}))  # the DEF bench player is not needed: everyone played
        self.assertEqual(result.status, "final")
        result = score(SQUAD, inputs({10: (0, "did_not_play"), 14: None}))  # now he is
        self.assertEqual((result.status, result.missing[0]["needed_for"]), ("incomplete", "substitute for 10"))

    def test_provisional_inputs_give_a_provisional_result(self):
        self.assertEqual(score(SQUAD, inputs(finality="provisional")).status, "provisional")
        mixed = inputs()
        mixed[21] = PlayerInput(2, "played", "round_stats", "provisional")
        self.assertEqual(score(SQUAD, mixed).status, "provisional")


if __name__ == "__main__":
    unittest.main()
