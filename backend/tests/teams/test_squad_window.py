import unittest
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.squad_window import reopening_time, squad_window
from tests.teams.data import MD1, MD1_KICKOFFS, MD2, MD2_KICKOFFS, fixture, rounds, scheduled_fixtures

IL = ZoneInfo("Asia/Jerusalem")


def at(*args) -> datetime:
    return datetime(*args, tzinfo=IL)


def finished_md1(last_end: datetime | None, **override):
    """Matchday 1 with its first two matches final; the last one ended at `last_end` (naive Israel time)."""
    fx = [fixture(7100, MD1, MD1_KICKOFFS[0], MD1_KICKOFFS[0] + timedelta(minutes=115)),
          fixture(7101, MD1, MD1_KICKOFFS[1], MD1_KICKOFFS[1] + timedelta(minutes=115)),
          fixture(7102, MD1, MD1_KICKOFFS[2], last_end, **override)]
    return fx + [fixture(7200 + i, MD2, k) for i, k in enumerate(MD2_KICKOFFS)]


class LockTest(unittest.TestCase):
    def test_open_before_the_first_lock_closes_30_minutes_before_first_kickoff(self):
        w = squad_window(rounds(), scheduled_fixtures(), at(2026, 3, 1, 12, 0))
        self.assertEqual((w.state, w.reason, w.editable), ("open", "open", True))
        self.assertEqual(w.closes_at, at(2026, 3, 10, 19, 15))
        self.assertEqual(w.next_matchday.round_id, MD1)

    def test_lock_is_exact(self):
        self.assertTrue(squad_window(rounds(), scheduled_fixtures(), at(2026, 3, 10, 19, 14, 59)).editable)
        w = squad_window(rounds(), scheduled_fixtures(), at(2026, 3, 10, 19, 15))
        self.assertEqual((w.state, w.reason), ("locked", "matchday_in_progress"))
        self.assertIsNone(w.opens_at)

    def test_locked_throughout_the_matchday(self):
        for t in (at(2026, 3, 10, 21, 0), at(2026, 3, 11, 12, 0), at(2026, 3, 12, 9, 0)):
            self.assertEqual(squad_window(rounds(), scheduled_fixtures(), t).reason, "matchday_in_progress")

    def test_utc_server_time_is_compared_as_an_instant(self):
        lock_utc = at(2026, 3, 10, 19, 15).astimezone(UTC)  # 17:15 UTC
        self.assertTrue(squad_window(rounds(), scheduled_fixtures(), lock_utc - timedelta(seconds=1)).editable)
        self.assertFalse(squad_window(rounds(), scheduled_fixtures(), lock_utc).editable)

    def test_naive_time_is_refused(self):
        with self.assertRaises(ValueError):
            squad_window(rounds(), scheduled_fixtures(), datetime(2026, 3, 1))


class ReopenTest(unittest.TestCase):
    def test_reopens_at_08_00_the_day_after_the_last_match(self):
        fx = finished_md1(datetime(2026, 3, 11, 23, 55))
        w = squad_window(rounds(), fx, at(2026, 3, 12, 7, 59))
        self.assertEqual((w.state, w.reason), ("locked", "awaiting_reopen"))
        self.assertEqual(w.opens_at, at(2026, 3, 12, 8, 0))
        w = squad_window(rounds(), fx, at(2026, 3, 12, 8, 0))
        self.assertEqual((w.state, w.closes_at), ("open", at(2026, 4, 7, 19, 15)))
        self.assertEqual((w.locked_matchday.round_id, w.next_matchday.round_id), (MD1, MD2))

    def test_a_match_ending_after_midnight_belongs_to_its_kickoff_day(self):
        # The 22:00 match ends at 00:13: still played on 11 March, so the window reopens on 12 March at 08:00.
        fx = finished_md1(datetime(2026, 3, 12, 0, 13))
        self.assertFalse(squad_window(rounds(), fx, at(2026, 3, 12, 7, 59)).editable)
        w = squad_window(rounds(), fx, at(2026, 3, 12, 8, 0))
        self.assertTrue(w.editable)
        self.assertEqual(w.locked_matchday.reopens_at, at(2026, 3, 12, 8, 0))

    def test_actual_completion_not_the_schedule(self):
        # The last match was suspended and finished three days late: the original schedule is ignored.
        fx = finished_md1(datetime(2026, 3, 14, 21, 30))
        self.assertEqual(squad_window(rounds(), fx, at(2026, 3, 13, 9, 0)).reason, "matchday_in_progress")
        self.assertEqual(squad_window(rounds(), fx, at(2026, 3, 15, 7, 0)).opens_at, at(2026, 3, 15, 8, 0))

    def test_unconfirmed_results_keep_the_squad_locked(self):
        late = at(2026, 3, 20, 12, 0)
        cases = {
            "not finished (postponed)": finished_md1(None, finished=False, status=1),
            "finished without an end time": finished_md1(None, finished=True, status=6),
            "uncertain status": finished_md1(datetime(2026, 3, 11, 23, 55), finished=True, status=3),
            "end time not reached yet": finished_md1(datetime(2026, 3, 25, 23, 55)),
        }
        for name, fx in cases.items():
            with self.subTest(name):
                w = squad_window(rounds(), fx, late)
                self.assertEqual((w.state, w.reason, w.opens_at), ("locked", "matchday_in_progress", None))

    def test_an_earlier_unfinished_matchday_keeps_the_squad_locked(self):
        fx = finished_md1(None, finished=False, status=1)  # matchday 1 still has a postponed match
        fx = [f if f.round_id == MD1 else fixture(f.id, MD2, f.kickoff, f.kickoff + timedelta(minutes=115)) for f in fx]
        w = squad_window(rounds(), fx, at(2026, 4, 20, 12, 0))
        self.assertEqual((w.state, w.locked_matchday.round_id), ("locked", MD1))

    def test_reopening_never_overrides_the_next_lock(self):
        # The next matchday locks (07:30) before the would-be reopening (08:00): no opening is promised.
        fx = finished_md1(datetime(2026, 3, 11, 23, 55))
        fx = [f for f in fx if f.round_id == MD1] + [fixture(7200, MD2, datetime(2026, 3, 12, 8, 0))]
        w = squad_window(rounds(), fx, at(2026, 3, 12, 7, 0))
        self.assertEqual((w.state, w.opens_at), ("locked", None))
        self.assertEqual(squad_window(rounds(), fx, at(2026, 3, 12, 7, 30)).reason, "matchday_in_progress")
        self.assertFalse(squad_window(rounds(), fx, at(2026, 3, 12, 8, 0)).editable)


class DaylightSavingTest(unittest.TestCase):
    def test_reopening_across_the_spring_change(self):
        # Israel moves to summer time early on Friday 27 March 2026.
        r = reopening_time(datetime(2026, 3, 26, 23, 30, tzinfo=IL))
        self.assertEqual((r, r.utcoffset()), (at(2026, 3, 27, 8, 0), timedelta(hours=3)))
        self.assertEqual(r.astimezone(UTC), datetime(2026, 3, 27, 5, 0, tzinfo=UTC))

    def test_reopening_across_the_autumn_change(self):
        # Back to winter time early on Sunday 25 October 2026.
        r = reopening_time(datetime(2026, 10, 24, 23, 50, tzinfo=IL))
        self.assertEqual((r.utcoffset(), r.astimezone(UTC)), (timedelta(hours=2), datetime(2026, 10, 25, 6, 0, tzinfo=UTC)))

    def test_completion_given_in_utc_uses_the_israel_calendar_day(self):
        # 22:30 UTC on 11 March is already 00:30 on 12 March in Israel.
        self.assertEqual(reopening_time(datetime(2026, 3, 11, 22, 30, tzinfo=UTC)), at(2026, 3, 13, 8, 0))


class FailClosedTest(unittest.TestCase):
    def test_inconsistent_or_missing_data(self):
        now = at(2026, 3, 1, 12, 0)
        cases = {
            "missing kickoff": scheduled_fixtures()[:-1] + [fixture(7201, MD2, None)],
            "ended before kickoff": [fixture(7100, MD1, MD1_KICKOFFS[0], MD1_KICKOFFS[0] - timedelta(hours=1))],
            "fixture of an unknown round": scheduled_fixtures() + [fixture(9999, 12345, datetime(2026, 5, 1, 20, 0))],
            "no fixtures at all": [],
        }
        for name, fx in cases.items():
            with self.subTest(name):
                w = squad_window(rounds(), fx, now)
                self.assertEqual((w.state, w.editable), ("unavailable", False))
                self.assertIn("חסומה", w.message)

    def test_season_over_and_unscheduled_next_matchday(self):
        fx = [fixture(7100 + i, MD1, k, k + timedelta(minutes=115)) for i, k in enumerate(MD1_KICKOFFS)]
        fx += [fixture(7200 + i, MD2, k, k + timedelta(minutes=115)) for i, k in enumerate(MD2_KICKOFFS)]
        self.assertEqual(squad_window(rounds(), fx, at(2026, 5, 1, 12, 0)).state, "season_over")
        only_md1 = fx[:3]  # matchday 2 exists but has no fixtures yet: no next lock would close the window
        self.assertEqual(squad_window(rounds(), only_md1, at(2026, 3, 20, 12, 0)).state, "unavailable")

    def test_serialized_window(self):
        d = squad_window(rounds(), scheduled_fixtures(), at(2026, 3, 1, 12, 0)).as_dict()
        self.assertEqual((d["state"], d["editable"], d["time_zone"]), ("open", True, "Asia/Jerusalem"))
        self.assertEqual(d["closes_at"], "2026-03-10T19:15:00+02:00")
        self.assertEqual(d["next_matchday"]["locks_at"], "2026-03-10T19:15:00+02:00")
