"""Shared, leakage-safe player-matchday dataset for the prediction algorithms (no models here).

One feature row per (season, round, player) and, kept apart, one target row per (season, round, player).

Cutoff: a round's cutoff is the earliest kickoff among its fixtures. A feature may only use fixtures
that kicked off strictly before the cutoff (`max_source_kickoff < cutoff_at` is checked on every row).
Sport5 times carry no timezone; they are compared as stored, which is consistent within the data.

Player universe of a round (players whose team has a fixture in the round):
- `in_season_appearance`: the player appeared for a team of this season before the cutoff;
  team = team of the latest such appearance;
- `pool_snapshot`: Sport5's player pool captured for this round before its cutoff (point in time);
- `previous_season_team`: appeared in the previous synced season for a club that plays this season
  (Sport5 duplicate team ids resolved through SPORT5_SAME_CLUB); transfer risk, labelled.
Players appearing in a round without a feature row get a target row with `in_feature_universe=False`.

Nothing unknown is filled from current data: past-season positions stay None (the assumed current
position is a separate, labelled column), prices and availability come only from pre-cutoff pool
snapshots, and points carry their quality label.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.ingestion.uefa_clubs import SPORT5_SAME_CLUB
from app.repositories.fantasy import WriteCounts
from app.scoring import rules
from app.scoring.models import EventType
from app.services.match_details import goals_from_points

DATASET_VERSION = "pd_v1"
FEATURES_COLLECTION = "prediction_features"
TARGETS_COLLECTION = "prediction_targets"
ROW_KEY = ("dataset_version", "season_id", "round_id", "player_id")
FORM_WINDOW = 3
WRITE_BATCH = 1000
CURRENT_RULES = "sport5_ucl_2026-10-19"  # app.scoring rules, validated against official season-12 data
SHOOTOUT_EVENTS = {10, 11}


class DatasetLeakageError(Exception):
    """A feature row would use information from its own round or later."""


# --- inputs -------------------------------------------------------------------------------------


@dataclass
class SeasonInfo:
    season_id: int
    start_year: int
    is_current: bool
    rounds: list[dict]  # {id, index, title}
    team_ids: set[int]


@dataclass
class DatasetInputs:
    seasons: list[SeasonInfo]
    fixtures: list[dict]  # stored fixtures (season_id, id, round_id, team_a_id, team_b_id, kickoff, is_finished, goals)
    appearances: list[dict]  # reconstructed player_match_stats rows
    raw_results: dict[tuple[int, int], dict] = field(default_factory=dict)  # (season, fixture) -> resultData
    official_round_points: dict[tuple[int, int, int], int] = field(default_factory=dict)  # (season, player, round)
    pool_snapshots: list[dict] = field(default_factory=list)  # player_snapshots rows
    uefa_strength: dict[tuple[int, int], dict] = field(default_factory=dict)  # (season, team) -> preseason doc


# --- per-appearance facts -----------------------------------------------------------------------


def _per_event(points: Any, value: int) -> int | None:
    if not isinstance(points, int) or points % value:
        return None
    n = points // value
    return n if n >= 0 else None


def appearance_events(app: dict, raw: dict | None) -> dict:
    """Event counts for one appearance: from the raw Sport5 events when stored, else recovered from the
    per-component points (fixed points per event). Unrecoverable counts are None."""
    if raw is not None:
        counts = Counter()
        for e in raw.get("GameEvents") or ():
            if e.get("PlayerId") != app["player_id"] or e.get("EventType") in SHOOTOUT_EVENTS:
                continue
            t = e.get("EventType")
            if t == EventType.GOAL:
                counts["own_goals" if e.get("IsOwnGoal") else "goals"] += 1
            elif t == EventType.ASSIST:
                counts["assists"] += 1
            elif t == EventType.YELLOW_CARD:
                counts["yellow_cards"] += 1
            elif t == EventType.RED_CARD:
                counts["red_cards"] += 1
            elif t == EventType.PENALTY_MISSED:
                counts["penalties_missed"] += 1
            elif t == EventType.PENALTY_SAVED:
                counts["penalties_saved"] += 1
        keys = ("goals", "own_goals", "assists", "yellow_cards", "red_cards", "penalties_missed", "penalties_saved")
        return {**{k: counts[k] for k in keys}, "events_source": "raw_events"}
    c = app.get("components") or {}
    return {
        "goals": goals_from_points(c.get("Goals"), app.get("position_code")),
        "own_goals": _per_event(c.get("OwnGoals"), rules.OWN_GOAL_POINTS),
        "assists": _per_event(c.get("Assists"), rules.ASSIST_POINTS),
        "yellow_cards": _per_event(c.get("YellowCards"), rules.YELLOW_CARD_POINTS),
        "red_cards": _per_event(c.get("RedCards"), rules.RED_CARD_POINTS),
        "penalties_missed": _per_event(c.get("PenaltiesMissed"), rules.PENALTY_MISSED_POINTS),
        "penalties_saved": _per_event(c.get("PenaltiesStopped"), rules.PENALTY_SAVED_POINTS),
        "events_source": "points_components",
    }


def points_quality(app: dict, current_season: bool) -> tuple[int | None, str]:
    """(points usable as observed fact, quality label) for one reconstructed appearance."""
    if app.get("points") is not None:
        if current_season:
            return app["points"], "reconstructed_validated_rules"
        return app["points"], "reconstructed_rules_unverified"
    if app.get("provisional_points") is not None:
        return None, "provisional_assumed_position"
    return None, "unavailable"


# --- builder ------------------------------------------------------------------------------------


@dataclass
class _App:
    season_id: int
    player_id: int
    fixture_id: int
    round_id: int
    team_id: int | None
    kickoff: datetime
    started: bool
    minutes: int
    goals_conceded: int
    points: int | None
    provisional_points: int | None
    quality: str
    position_code: int | None
    position_code_assumed: int | None
    events: dict


def _canonical(team_id: int | None) -> int | None:
    return SPORT5_SAME_CLUB.get(team_id, team_id) if team_id is not None else None


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _ratio(a: float | None, b: float | None) -> float | None:
    return round(a / b, 4) if a is not None and b else None


def _sum_known(values: list[int | None]) -> int | None:
    return None if any(v is None for v in values) else sum(values)


@dataclass
class DatasetBuild:
    features: list[dict]
    targets: list[dict]
    stats: dict[str, Any]


def build_dataset(inputs: DatasetInputs, built_at: datetime, dataset_version: str = DATASET_VERSION) -> DatasetBuild:
    fixtures = {(f["season_id"], f["id"]): f for f in inputs.fixtures}
    seasons = {s.season_id: s for s in inputs.seasons}
    by_start_year = {s.start_year: s for s in inputs.seasons}
    round_index = {(s.season_id, r["id"]): r["index"] for s in inputs.seasons for r in s.rounds}

    apps: list[_App] = []
    for a in inputs.appearances:
        if a.get("source", "reconstructed") != "reconstructed" or a.get("appearance_status") == "rejected":
            continue
        f = fixtures.get((a["season_id"], a["fixture_id"]))
        if f is None or not f.get("is_finished") or f.get("kickoff") is None:
            continue
        season = seasons[a["season_id"]]
        pts, quality = points_quality(a, season.is_current)
        apps.append(_App(
            season_id=a["season_id"], player_id=a["player_id"], fixture_id=a["fixture_id"], round_id=a["round_id"],
            team_id=a.get("team_id"), kickoff=f["kickoff"], started=bool(a.get("started")), minutes=a.get("minutes") or 0,
            goals_conceded=a.get("goals_conceded") or 0, points=pts, provisional_points=a.get("provisional_points", pts),
            quality=quality, position_code=a.get("position_code"), position_code_assumed=a.get("position_code_assumed"),
            events=appearance_events(a, inputs.raw_results.get((a["season_id"], a["fixture_id"]))),
        ))
    apps.sort(key=lambda x: (x.kickoff, x.fixture_id, x.player_id))
    app_kickoffs = [x.kickoff for x in apps]

    finished = sorted((f for f in inputs.fixtures if f.get("is_finished") and f.get("kickoff") is not None),
                      key=lambda f: (f["kickoff"], f["id"]))
    snapshots = defaultdict(dict)
    for s in inputs.pool_snapshots:
        snapshots[(s["season_id"], s["round_id"])][s["player_id"]] = s

    features: list[dict] = []
    targets: list[dict] = []
    stats = Counter()

    for season in sorted(inputs.seasons, key=lambda s: s.start_year):
        season_fixtures = [f for f in inputs.fixtures if f["season_id"] == season.season_id]
        prev = by_start_year.get(season.start_year - 1)
        for rnd in sorted(season.rounds, key=lambda r: r["index"]):
            round_fx = [f for f in season_fixtures if f["round_id"] == rnd["id"] and f.get("kickoff") is not None]
            if not round_fx:
                continue
            cutoff = min(f["kickoff"] for f in round_fx)
            n_hist = bisect_left(app_kickoffs, cutoff)  # appearances strictly before the cutoff
            history = apps[:n_hist]
            season_hist = [x for x in history if x.season_id == season.season_id]
            prev_hist = [x for x in history if prev is not None and x.season_id == prev.season_id]
            fixtures_before = [f for f in finished if f["kickoff"] < cutoff]
            season_fx_before = [f for f in fixtures_before if f["season_id"] == season.season_id]

            team_fixtures_in_round = defaultdict(list)
            for f in round_fx:
                team_fixtures_in_round[f["team_a_id"]].append(f)
                team_fixtures_in_round[f["team_b_id"]].append(f)
            is_knockout = len(round_fx) * 2 < len(season.team_ids)
            is_final = len(round_fx) == 1 and rnd["index"] == max(r["index"] for r in season.rounds)

            # Universe ---------------------------------------------------------------------------
            universe: dict[int, dict] = {}
            for x in season_hist:  # chronological: the last appearance wins
                universe[x.player_id] = {"team_id": x.team_id, "team_source": "in_season_appearance", "last_kickoff": x.kickoff}
            snap = {}
            for s in snapshots.get((season.season_id, rnd["id"]), {}).values():
                if s.get("first_synced_at") is not None and s["first_synced_at"] < cutoff:
                    snap[s["player_id"]] = s
            for pid, s in snap.items():
                known = universe.get(pid)
                if known is None:
                    universe[pid] = {"team_id": s["team_id"], "team_source": "pool_snapshot", "last_kickoff": None}
                elif known["team_id"] != s["team_id"]:
                    known.update(team_id=s["team_id"], team_source="pool_snapshot", team_conflict=True)
            if prev is not None:
                season_canonical = {_canonical(t) for t in season.team_ids}
                last_prev_team = {}
                for x in prev_hist:
                    last_prev_team[x.player_id] = x.team_id
                for pid, team in last_prev_team.items():
                    if pid in universe or _canonical(team) not in season_canonical:
                        continue
                    team_now = next(t for t in season.team_ids if _canonical(t) == _canonical(team))
                    universe[pid] = {"team_id": team_now, "team_source": "previous_season_team", "last_kickoff": None}

            # Aggregates before the cutoff ------------------------------------------------------
            player_apps = defaultdict(list)
            for x in season_hist:
                player_apps[x.player_id].append(x)
            prev_apps = defaultdict(list)
            for x in prev_hist:
                prev_apps[x.player_id].append(x)
            team_stats = _team_stats(season_fx_before)
            team_recent = defaultdict(list)  # team -> its fixtures before the cutoff, oldest first
            for f in season_fx_before:
                team_recent[f["team_a_id"]].append(f["id"])
                team_recent[f["team_b_id"]].append(f["id"])
            minutes_by_player_fixture = {(x.player_id, x.fixture_id): x for x in season_hist}

            for pid, u in sorted(universe.items()):
                team = u["team_id"]
                fxs = sorted(team_fixtures_in_round.get(team, []), key=lambda f: (f["kickoff"], f["id"]))
                if not fxs:
                    stats["skipped_no_fixture_in_round"] += 1
                    continue
                own = player_apps.get(pid, [])
                prv = prev_apps.get(pid, [])
                used = [x.kickoff for x in own] + [x.kickoff for x in prv] + [f["kickoff"] for f in season_fx_before]
                max_source = max(used) if used else None
                if max_source is not None and max_source >= cutoff:
                    raise DatasetLeakageError(f"season {season.season_id} round {rnd['id']} player {pid}: source {max_source} >= cutoff {cutoff}")
                row = {
                    "dataset_version": dataset_version, "season_id": season.season_id,
                    "target_season": f"{season.start_year}/{(season.start_year + 1) % 100:02d}",
                    "round_id": rnd["id"], "round_index": rnd["index"], "is_knockout": is_knockout, "is_final": is_final,
                    "player_id": pid, "team_id": team, "team_source": u["team_source"], "team_conflict": u.get("team_conflict", False),
                    "cutoff_at": cutoff, "built_at": built_at, "max_source_kickoff": max_source,
                    "fixtures": [_fixture_context(f, team, season.season_id, inputs.uefa_strength, cutoff, is_final) for f in fxs],
                    "n_fixtures": len(fxs),
                }
                row.update(_position_and_availability(own, prv, snap.get(pid), season))
                row.update(_history_features(own, team_recent.get(team, []), minutes_by_player_fixture, pid))
                row.update({f"prev_{k}": v for k, v in _season_summary(prv).items()})
                row["prev_season_id"] = prev.season_id if prev else None
                row.update(_team_features(team, team_stats, "team"))
                row.update(_strength_features(season.season_id, team, inputs.uefa_strength, cutoff, "team"))
                opp = row["fixtures"]
                row["opp_weighted_strength_mean"] = _mean([f["opp_weighted_strength"] for f in opp if f["opp_weighted_strength"] is not None])
                row["opp_goals_against_per_match_mean"] = _mean(
                    [team_stats[f["opponent_team_id"]]["goals_against_per_match"] for f in opp
                     if team_stats.get(f["opponent_team_id"], {}).get("goals_against_per_match") is not None])
                row["opp_goals_for_per_match_mean"] = _mean(
                    [team_stats[f["opponent_team_id"]]["goals_for_per_match"] for f in opp
                     if team_stats.get(f["opponent_team_id"], {}).get("goals_for_per_match") is not None])
                row["provenance"] = {
                    "source_fixtures_used": len(season_fx_before),
                    "source_appearances_used": len(own) + len(prv),
                    "sources": ["fixtures", "player_match_stats(reconstructed)", "fixture_results", "player_snapshots",
                                "uefa_club_strength_preseason"],
                    "scoring_rules": CURRENT_RULES,
                    "uefa_snapshot_sha256": (inputs.uefa_strength.get((season.season_id, team)) or {}).get("snapshot_sha256"),
                    "pool_snapshot_synced_at": snap[pid].get("first_synced_at") if pid in snap else None,
                }
                features.append(row)
                stats[f"rows_{u['team_source']}"] += 1

            # Targets ----------------------------------------------------------------------------
            round_apps = defaultdict(list)
            for x in apps:
                if x.season_id == season.season_id and x.round_id == rnd["id"]:
                    round_apps[x.player_id].append(x)
            incomplete = {f["id"] for f in round_fx if "incomplete_lineup" in _match_issues(inputs, season.season_id, f["id"])}
            feature_rows = {r["player_id"]: r for r in features if r["season_id"] == season.season_id and r["round_id"] == rnd["id"]}
            if not all(f.get("is_finished") for f in round_fx):
                continue  # targets only for completed rounds
            for pid in sorted(set(feature_rows) | set(round_apps)):
                targets.append(_target(dataset_version, season, rnd, pid, round_apps.get(pid, []), feature_rows.get(pid),
                                       inputs.official_round_points.get((season.season_id, pid, rnd["id"])), incomplete))
    stats["features"] = len(features)
    stats["targets"] = len(targets)
    return DatasetBuild(features=features, targets=targets, stats=dict(stats))


def _match_issues(inputs: DatasetInputs, season_id: int, fixture_id: int) -> set[str]:
    raw = inputs.raw_results.get((season_id, fixture_id))
    if raw is None:
        return set()
    comp = raw.get("GameCompositionModel") or {}
    issues = set()
    for side in ("Team1", "Team2"):
        if len((comp.get(side) or {}).get("Play") or ()) != 11:
            issues.add("incomplete_lineup")
    return issues


def _fixture_context(f: dict, team: int, season_id: int, strength: dict, cutoff: datetime, is_final: bool) -> dict:
    opponent = f["team_b_id"] if f["team_a_id"] == team else f["team_a_id"]
    out = {"fixture_id": f["id"], "kickoff": f["kickoff"], "opponent_team_id": opponent,
           "is_home": f["team_a_id"] == team, "neutral_venue_possible": is_final}
    s = _strength_features(season_id, opponent, strength, cutoff, "opp")
    out.update({k: v for k, v in s.items()})
    return out


def _strength_features(season_id: int, team: int, strength: dict, cutoff: datetime, prefix: str) -> dict:
    doc = strength.get((season_id, team))
    if doc is None:
        return {f"{prefix}_weighted_strength": None, f"{prefix}_uefa_missing_ranking": None, f"{prefix}_uefa_official_coefficient": None,
                f"{prefix}_uefa_association_floor": None, f"{prefix}_uefa_source": "missing", f"{prefix}_uefa_point_in_time": None}
    retrieved = doc.get("retrieved_at")
    if retrieved is not None and retrieved.tzinfo is not None:
        retrieved = retrieved.replace(tzinfo=None)
    return {
        f"{prefix}_weighted_strength": doc.get("weighted_strength"),
        f"{prefix}_uefa_missing_ranking": doc.get("ranking_presence") != "ranked",
        f"{prefix}_uefa_official_coefficient": doc.get("official_ten_year_coefficient"),
        f"{prefix}_uefa_association_floor": doc.get("association_floor_applied"),
        f"{prefix}_uefa_source": doc.get("feature_version"),
        # True only if the ranking was captured before the cutoff; later captures are retrospective
        # reconstructions of the final pre-season ranking.
        f"{prefix}_uefa_point_in_time": retrieved is not None and retrieved < cutoff,
    }


def _team_stats(fixtures_before: list[dict]) -> dict[int, dict]:
    acc = defaultdict(lambda: Counter())
    for f in fixtures_before:
        a, b, ga, gb = f["team_a_id"], f["team_b_id"], f.get("team_a_goals"), f.get("team_b_goals")
        if ga is None or gb is None:
            continue
        for team, gf, gaa in ((a, ga, gb), (b, gb, ga)):
            acc[team]["matches"] += 1
            acc[team]["gf"] += gf
            acc[team]["ga"] += gaa
            acc[team]["cs"] += gaa == 0
    return {t: {"matches": c["matches"], "goals_for_per_match": _ratio(c["gf"], c["matches"]),
                "goals_against_per_match": _ratio(c["ga"], c["matches"]), "clean_sheet_rate": _ratio(c["cs"], c["matches"])}
            for t, c in acc.items()}


def _team_features(team: int, team_stats: dict, prefix: str) -> dict:
    s = team_stats.get(team, {})
    return {f"{prefix}_matches_before": s.get("matches", 0),
            f"{prefix}_goals_for_per_match": s.get("goals_for_per_match"),
            f"{prefix}_goals_against_per_match": s.get("goals_against_per_match"),
            f"{prefix}_clean_sheet_rate": s.get("clean_sheet_rate")}


def _season_summary(apps: list[_App]) -> dict:
    n = len(apps)
    known = [x.points for x in apps if x.points is not None]
    prov = [x.provisional_points for x in apps]
    minutes = sum(x.minutes for x in apps)
    def total(key):
        vals = [x.events.get(key) for x in apps]
        return _sum_known(vals) if apps else 0
    return {
        "apps": n,
        "starts": sum(x.started for x in apps),
        "minutes": minutes,
        "points_known_sum": sum(known) if known else (0 if not apps else None),
        "points_known_apps": len(known),
        "points_avg_known": _mean(known),
        "points_coverage": _ratio(len(known), n),
        "provisional_points_avg": _mean(prov) if prov and all(p is not None for p in prov) else None,
        "goals": total("goals"),
        "assists": total("assists"),
        "yellow_cards": total("yellow_cards"),
        "red_cards": total("red_cards"),
        "clean_sheets_60": sum(x.minutes >= rules.FULL_MINUTES_THRESHOLD and x.goals_conceded == 0 for x in apps),
        "goals_per_90": _ratio(total("goals"), minutes / 90) if minutes else None,
        "assists_per_90": _ratio(total("assists"), minutes / 90) if minutes else None,
    }


def _history_features(own: list[_App], team_fixture_ids: list[int], by_pf: dict, pid: int) -> dict:
    s = _season_summary(own)
    team_matches = len(team_fixture_ids)
    last_team = team_fixture_ids[-FORM_WINDOW:]
    form_apps = own[-FORM_WINDOW:]
    form_points = [x.points for x in form_apps]
    quality = Counter(x.quality for x in own)
    return {
        **s,
        "sub_apps": s["apps"] - s["starts"],
        "minutes_per_app": _ratio(s["minutes"], s["apps"]),
        "team_matches_played_before": team_matches,
        "appearance_rate": _ratio(s["apps"], team_matches),
        "start_rate": _ratio(s["starts"], team_matches),
        "form_last3_points_avg": _mean([p for p in form_points if p is not None]),
        "form_last3_points_complete": bool(form_apps) and all(p is not None for p in form_points),
        "form_last3_team_minutes": sum(by_pf[(pid, f)].minutes for f in last_team if (pid, f) in by_pf),
        "form_last3_team_starts": sum(by_pf[(pid, f)].started for f in last_team if (pid, f) in by_pf),
        "form_last3_team_matches": len(last_team),
        "points_quality_counts": dict(quality),
        "points_history_quality": ("none" if not own else "complete" if s["points_known_apps"] == s["apps"] else
                                   "partial" if s["points_known_apps"] else "unknown"),
    }


def _position_and_availability(own: list[_App], prv: list[_App], snap: dict | None, season: SeasonInfo) -> dict:
    out = {"position_code": None, "position_source": "unknown", "position_code_assumed": None,
           "price": None, "injured_status_code": None, "expelled_status_code": None, "missing_status_code": None,
           "availability_source": "not_captured_before_cutoff"}
    if snap is not None:
        out.update(position_code=snap.get("position_code"), position_source="pool_snapshot_before_cutoff",
                   price=snap.get("price"), injured_status_code=snap.get("injured_status_code"),
                   expelled_status_code=snap.get("expelled_status_code"), missing_status_code=snap.get("missing_status_code"),
                   availability_source="pool_snapshot_before_cutoff")
    elif season.is_current:
        known = [x.position_code for x in own if x.position_code is not None]
        if known:  # season-12 rows are scored with the player's position in the same season's pool
            out.update(position_code=known[-1], position_source="current_season_pool")
    assumed = [x.position_code_assumed for x in own + prv if x.position_code_assumed is not None]
    if out["position_code"] is None and assumed:
        out["position_code_assumed"] = assumed[-1]  # labelled assumption, never copied into position_code
    return out


def _target(version: str, season: SeasonInfo, rnd: dict, pid: int, played: list[_App], feature_row: dict | None,
            official: int | None, incomplete: set[int]) -> dict:
    appeared = bool(played)
    strict = _sum_known([x.points for x in played]) if played else 0
    provisional = _sum_known([x.provisional_points for x in played]) if played else 0
    if official is not None:
        value, quality = official, "official"
    elif not appeared:
        lineup_doubt = feature_row is not None and any(f["fixture_id"] in incomplete for f in feature_row["fixtures"])
        value, quality = 0, "no_appearance_lineup_incomplete" if lineup_doubt else "no_appearance"
    elif strict is not None:
        value = strict
        quality = "reconstructed_validated_rules" if season.is_current else "reconstructed_rules_unverified"
    elif provisional is not None:
        value, quality = None, "provisional_assumed_position"
    else:
        value, quality = None, "unavailable"
    def total(key):
        return _sum_known([x.events.get(key) for x in played]) if played else 0
    team_played = played[-1].team_id if played else None
    return {
        "dataset_version": version, "season_id": season.season_id, "round_id": rnd["id"], "round_index": rnd["index"],
        "player_id": pid, "in_feature_universe": feature_row is not None,
        "team_id_feature": feature_row["team_id"] if feature_row else None, "team_id_played": team_played,
        "team_changed": feature_row is not None and team_played is not None and team_played != feature_row["team_id"],
        "appeared": appeared, "fixtures_played": [x.fixture_id for x in played], "matches_played": len(played),
        "minutes": sum(x.minutes for x in played), "started": any(x.started for x in played),
        "goals": total("goals"), "assists": total("assists"),
        "clean_sheet_60": any(x.minutes >= rules.FULL_MINUTES_THRESHOLD and x.goals_conceded == 0 for x in played),
        "target_points": value, "target_quality": quality,
        "reconstructed_points": strict, "provisional_points": provisional, "official_points": official,
        "scoring_rules": CURRENT_RULES, "scoring_rules_verified": season.is_current,
    }


# --- loading and storage -----------------------------------------------------------------------


async def load_inputs(repo) -> DatasetInputs:
    """Read-only load of every stored season (repository reads only)."""
    seasons = []
    for season_id, first_round, teams in await repo.seasons_with_teams():
        season_doc = await repo.document("seasons", {"id": season_id})
        rounds = await repo.documents("rounds", {"season_id": season_id})
        seasons.append(SeasonInfo(season_id, first_round.year, bool(season_doc.get("is_current")),
                                  [{"id": r["id"], "index": r["index"], "title": r.get("title")} for r in rounds], set(teams)))
    fixtures = await repo.documents("fixtures", {})
    appearances = await repo.documents("player_match_stats", {"source": "reconstructed"})
    raw = {(d["season_id"], d["fixture_id"]): d["result_data"] for d in await repo.documents("fixture_results", {})}
    official = {(d["season_id"], d["player_id"], d["round_id"]): d["points"]
                for d in await repo.documents("player_round_stats", {"source": "official"}) if d.get("points") is not None}
    snaps = await repo.documents("player_snapshots", {})
    strength = {(d["sport5_season_id"], d["sport5_team_id"]): d
                for d in await repo.documents("uefa_club_strength_preseason", {})}
    return DatasetInputs(seasons, fixtures, appearances, raw, official, snaps, strength)


async def write_dataset(repo, build: DatasetBuild, synced_at: datetime, dataset_version: str = DATASET_VERSION) -> dict:
    """Upsert this version's rows, then remove rows of the same version the build no longer produces.
    Other dataset versions and every source collection are never touched."""
    await repo.ensure_indexes()
    written = {}
    for name, docs in ((FEATURES_COLLECTION, build.features), (TARGETS_COLLECTION, build.targets)):
        total = WriteCounts()
        for start in range(0, len(docs), WRITE_BATCH):  # Atlas drops very large single bulk writes
            w = await repo.upsert(name, docs[start:start + WRITE_BATCH], ROW_KEY, synced_at)
            total = WriteCounts(total.inserted + w.inserted, total.updated + w.updated)
        written[name] = total
    removed = {
        name: await repo.delete_stale(name, {"dataset_version": dataset_version}, synced_at)
        for name in (FEATURES_COLLECTION, TARGETS_COLLECTION)
    }
    return {"written": written, "removed": removed}


def summarize(build: DatasetBuild) -> list[str]:
    """Coverage and missing-value report per season."""
    lines = []
    by_season = defaultdict(list)
    for r in build.features:
        by_season[r["season_id"]].append(r)
    targets = defaultdict(list)
    for t in build.targets:
        targets[t["season_id"]].append(t)
    for sid in sorted(set(by_season) | set(targets)):
        rows, tg = by_season[sid], targets[sid]
        missing = {k: sum(r[k] is None for r in rows) for k in
                   ("position_code", "price", "points_avg_known", "goals", "team_weighted_strength", "opp_weighted_strength_mean")}
        lines.append(f"season {sid}: {len(rows)} feature rows in {len({r['round_id'] for r in rows})} rounds; "
                     f"sources {dict(Counter(r['team_source'] for r in rows))}")
        lines.append(f"  missing: {missing}")
        lines.append(f"  position source {dict(Counter(r['position_source'] for r in rows))}; "
                     f"history quality {dict(Counter(r['points_history_quality'] for r in rows))}; "
                     f"UEFA missing ranking (team) {sum(bool(r['team_uefa_missing_ranking']) for r in rows)}")
        lines.append(f"  targets {len(tg)}: {dict(Counter(t['target_quality'] for t in tg))}; "
                     f"appeared without feature row {sum(t['appeared'] and not t['in_feature_universe'] for t in tg)}; "
                     f"team changed {sum(t['team_changed'] for t in tg)}")
    lines.append(f"stats {build.stats}")
    return lines


PREVIEW_FIELDS = (
    "season_id", "round_index", "player_id", "team_id", "team_source", "position_code", "position_source", "position_code_assumed",
    "apps", "starts", "minutes", "points_avg_known", "points_coverage", "form_last3_points_avg", "goals", "assists",
    "team_weighted_strength", "team_uefa_missing_ranking", "opp_weighted_strength_mean", "n_fixtures", "price",
    "availability_source", "cutoff_at", "max_source_kickoff",
)


def preview_rows(build: DatasetBuild, season_id: int | None, round_index: int | None, limit: int) -> list[dict]:
    rows = [r for r in build.features
            if (season_id is None or r["season_id"] == season_id) and (round_index is None or r["round_index"] == round_index)]
    rows.sort(key=lambda r: (-(r["apps"] or 0), -(r["minutes"] or 0), r["player_id"]))
    out = []
    for r in rows[:limit]:
        p = {k: r.get(k) for k in PREVIEW_FIELDS}
        p["fixtures"] = [{k: f[k] for k in ("fixture_id", "opponent_team_id", "is_home", "opp_weighted_strength", "opp_uefa_missing_ranking")}
                         for f in r["fixtures"]]
        out.append(p)
    return out
