"""Transfer-window reopening (squad_window rule 3): 08:00 Israel time on the day after the matchday's last
playing date, once every match is confirmed final. Sport5's end times are publication times and never move the
reopening to another day. Shaped on round 290 (matchday 6): matches on 8-9 December 2026, final statuses with end
times published up to the next morning (08:04-08:14) or later; reopening 10 December 08:00."""
import unittest
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.models.fantasy import Round
from app.services.squad_window import PLAYED_WITHIN, playing_time, squad_window
from tests.teams.data import fixture, squad
from tests.teams.test_round_entries import EntryTestCase, three_transfers

IL = ZoneInfo("Asia/Jerusalem")
MD6, MD7 = 290, 291


def at(*args) -> datetime:
    return datetime(*args, tzinfo=IL)


def rounds() -> list[Round]:
    return [Round(id=rid, index=i, stage_id=None, round_type_code=None, title=None, start=None, end=None,
                  is_current=i == 6) for i, rid in ((6, MD6), (7, MD7))]


# Round 290's kickoffs (naive Israel time) and the end times Sport5 published for its last evening.
DAY1 = [datetime(2026, 12, 8, 19, 45), datetime(2026, 12, 8, 22, 0)]
DAY2 = [datetime(2026, 12, 9, 19, 45), datetime(2026, 12, 9, 22, 0), datetime(2026, 12, 9, 22, 0)]
MD7_KICKOFFS = [datetime(2027, 1, 19, 19, 45), datetime(2027, 1, 20, 22, 0)]


def md6(ends: list[datetime | None], **last) -> list:
    """Matchday 6 with the given end times for its five matches (None: no final result); `last` overrides the
    final match's fixture fields (e.g. finished=False, status=1, or kickoff=...)."""
    kickoffs = DAY1 + DAY2
    out = []
    for i, (k, e) in enumerate(zip(kickoffs, ends)):
        kw = last if i == len(kickoffs) - 1 else {}
        out.append(fixture(2600 + i, MD6, kw.pop("kickoff", k), e, **kw))
    return out + [fixture(2700 + i, MD7, k) for i, k in enumerate(MD7_KICKOFFS)]


ON_TIME = [datetime(2026, 12, 8, 21, 40), datetime(2026, 12, 8, 23, 55), datetime(2026, 12, 9, 21, 40),
           datetime(2026, 12, 9, 23, 54), datetime(2026, 12, 9, 23, 59)]
# What Sport5 actually stored for round 290: end times are when it published the final status.
PUBLISHED_NEXT_MORNING = [datetime(2026, 12, 9, 16, 24), datetime(2026, 12, 9, 0, 4), datetime(2026, 12, 10, 0, 9),
                          datetime(2026, 12, 10, 8, 4), datetime(2026, 12, 10, 8, 14)]
PUBLISHED_LATE_EVENING = ON_TIME[:4] + [datetime(2026, 12, 10, 21, 30)]


class ReopeningDateTest(unittest.TestCase):
    def test_games_on_8_and_9_december_reopen_on_10_december_at_08_00(self):
        w = squad_window(rounds(), md6(ON_TIME), at(2026, 12, 10, 7, 59, 59))
        self.assertEqual((w.state, w.reason, w.opens_at), ("locked", "awaiting_reopen", at(2026, 12, 10, 8, 0)))
        w = squad_window(rounds(), md6(ON_TIME), at(2026, 12, 10, 8, 0))
        self.assertEqual((w.state, w.editable), ("open", True))
        self.assertEqual(w.locked_matchday.reopens_at, at(2026, 12, 10, 8, 0))

    def test_round_290_end_times_published_the_next_morning_do_not_move_the_reopening(self):
        # Sport5 stored end times of 08:04-08:14 on 10 December; read at 10:51, when they had been published.
        w = squad_window(rounds(), md6(PUBLISHED_NEXT_MORNING), at(2026, 12, 10, 10, 51))
        self.assertTrue(w.editable)
        self.assertEqual(w.locked_matchday.reopens_at, at(2026, 12, 10, 8, 0))
        self.assertEqual(w.locked_matchday.completed_at, at(2026, 12, 10, 8, 14))  # kept, as the confirmation time

    def test_final_statuses_published_late_on_10_december(self):
        fx = md6(PUBLISHED_LATE_EVENING)
        # Until the last result is published the matchday is not confirmed final: editing stays blocked.
        before = squad_window(rounds(), fx, at(2026, 12, 10, 21, 29))
        self.assertEqual((before.editable, before.reason), (False, "matchday_in_progress"))
        # Once published, editing is open at once: the calendar reopening (10 December 08:00) has passed.
        after = squad_window(rounds(), fx, at(2026, 12, 10, 21, 30))
        self.assertTrue(after.editable)
        self.assertEqual(after.locked_matchday.reopens_at, at(2026, 12, 10, 8, 0))

    def test_publication_delay_never_changes_the_calendar_date(self):
        for delay in (timedelta(hours=1), timedelta(hours=10), timedelta(hours=18), timedelta(hours=40)):
            with self.subTest(delay=delay):
                fx = md6(ON_TIME[:4] + [DAY2[-1] + delay])
                w = squad_window(rounds(), fx, at(2026, 12, 12, 12, 0))
                self.assertEqual((w.editable, w.locked_matchday.reopens_at), (True, at(2026, 12, 10, 8, 0)))

    def test_not_confirmed_final_keeps_editing_blocked_whatever_the_date(self):
        late = at(2026, 12, 15, 12, 0)
        cases = {
            "still scheduled (status 1)": md6(ON_TIME[:4] + [None], finished=False, status=1),
            "finished without an end time": md6(ON_TIME[:4] + [None], finished=True, status=6),
            "result under another status": md6(ON_TIME, finished=True, status=3),
            "end time in the future": md6(ON_TIME[:4] + [datetime(2026, 12, 20, 8, 0)]),
        }
        for name, fx in cases.items():
            with self.subTest(name):
                w = squad_window(rounds(), fx, late)
                self.assertEqual((w.state, w.reason, w.opens_at), ("locked", "matchday_in_progress", None))

    def test_postponed_match_blocks_until_played_then_counts_from_its_new_date(self):
        # Postponed from 9 to 16 December: unplayed, the matchday stays locked past 10 December.
        postponed = md6(ON_TIME[:4] + [None], kickoff=datetime(2026, 12, 16, 20, 0), finished=False, status=1)
        self.assertFalse(squad_window(rounds(), postponed, at(2026, 12, 12, 9, 0)).editable)
        # Played on its new date: the window reopens on 17 December at 08:00, not on 10 December.
        played = md6(ON_TIME[:4] + [datetime(2026, 12, 16, 21, 55)], kickoff=datetime(2026, 12, 16, 20, 0))
        self.assertEqual(squad_window(rounds(), played, at(2026, 12, 17, 7, 0)).opens_at, at(2026, 12, 17, 8, 0))
        self.assertTrue(squad_window(rounds(), played, at(2026, 12, 17, 8, 0)).editable)

    def test_match_played_days_after_its_stated_kickoff_counts_from_its_end(self):
        # Suspended on 9 December and completed on 12 December without a new kickoff: the 9 December kickoff is
        # not when it was played, so the reopening (13 December) can only be later, never earlier.
        fx = md6(ON_TIME[:4] + [datetime(2026, 12, 12, 21, 0)])
        self.assertFalse(squad_window(rounds(), fx, at(2026, 12, 12, 22, 0)).editable)
        self.assertEqual(squad_window(rounds(), fx, at(2026, 12, 12, 22, 0)).opens_at, at(2026, 12, 13, 8, 0))

    def test_playing_time_threshold(self):
        kickoff = at(2026, 12, 9, 22, 0)
        self.assertEqual(playing_time(kickoff, kickoff + PLAYED_WITHIN), kickoff)
        self.assertEqual(playing_time(kickoff, kickoff + PLAYED_WITHIN + timedelta(seconds=1)),
                         kickoff + PLAYED_WITHIN + timedelta(seconds=1))

    def test_next_matchday_deadline_is_30_minutes_before_its_first_kickoff(self):
        w = squad_window(rounds(), md6(PUBLISHED_NEXT_MORNING), at(2026, 12, 10, 12, 0))
        self.assertEqual((w.closes_at, w.next_matchday.round_id), (at(2027, 1, 19, 19, 15), MD7))
        self.assertTrue(squad_window(rounds(), md6(ON_TIME), at(2027, 1, 19, 19, 14, 59)).editable)
        self.assertFalse(squad_window(rounds(), md6(ON_TIME), at(2027, 1, 19, 19, 15)).editable)

    def test_utc_server_time(self):
        eight = at(2026, 12, 10, 8, 0).astimezone(UTC)  # 06:00 UTC
        self.assertFalse(squad_window(rounds(), md6(ON_TIME), eight - timedelta(seconds=1)).editable)
        self.assertTrue(squad_window(rounds(), md6(ON_TIME), eight).editable)


class ReopeningApiTest(EntryTestCase):
    """Through the API with the round-290 shape: reads write nothing to squads; saves follow the window."""

    def setUp(self):
        super().setUp()
        from tests.teams.data import LEAGUE
        self.R1 = LEAGUE[0]
        # Matchday 1 played on two days, its last results published the next morning (round 290's pattern).
        kick = [datetime(2026, 9, 16, 19, 45), datetime(2026, 9, 17, 22, 0)]
        ends = [datetime(2026, 9, 16, 21, 40), datetime(2026, 9, 18, 8, 14)]
        docs = self.db["fixtures"].docs
        md1 = [d for d in docs if d["round_id"] == self.R1]
        for d, k, e in zip(md1, kick, ends):
            d.update(kickoff=k, ended_at=e, is_finished=True, status_code=6)

    def test_window_reopens_08_00_after_the_last_playing_day_and_saves_follow_it(self):
        self.saved(self.alice, squad(), None)  # before matchday 1
        before = [dict(d) for d in self.db["fantasy_teams"].docs]
        self.now = datetime(2026, 9, 18, 7, 59, tzinfo=IL)
        window = self.alice.get("/api/transfer-window").json()["window"]
        self.assertEqual((window["state"], window["opens_at"]), ("locked", None))  # 08:14 publication not reached
        self.now = datetime(2026, 9, 18, 8, 20, tzinfo=IL)
        window = self.alice.get("/api/transfer-window").json()["window"]
        self.assertEqual((window["state"], window["locked_matchday"]["reopens_at"]), ("open", "2026-09-18T08:00:00+03:00"))
        self.assertEqual(self.db["fantasy_teams"].docs, before)  # reading the window wrote nothing to squads
        self.assertEqual(self.load(self.alice)["team"]["squad"], squad())
        res = self.save(self.alice, three_transfers(), 1)
        self.assertEqual(res.status_code, 200, res.text)  # transfers counted and accepted as usual

    def test_saving_before_the_reopening_is_refused_and_changes_nothing(self):
        self.saved(self.alice, squad(), None)
        before = [dict(d) for d in self.db["fantasy_teams"].docs]
        self.now = datetime(2026, 9, 17, 23, 0, tzinfo=IL)
        res = self.save(self.alice, three_transfers(), 1)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "squad_locked"))
        self.assertEqual(self.db["fantasy_teams"].docs, before)
