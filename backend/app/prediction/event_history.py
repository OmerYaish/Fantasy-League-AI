"""Read-only, in-memory event inputs. Does not rebuild or overwrite pd_v1 or source collections."""
from __future__ import annotations

from app.scoring import rules
from app.scoring.models import EventType
from app.services.prediction_dataset import appearance_events


def prepare_event_history(fixtures: list[dict], appearances: list[dict], results: list[dict]) -> tuple[list[dict], list[dict]]:
    raw = {(d["season_id"], d["fixture_id"]): d["result_data"] for d in results}
    out = []
    for f in fixtures:
        row = {k: v for k, v in f.items() if k != "_id"}
        result = raw.get((f["season_id"], f["id"]))
        events = result.get("GameEvents") if result is not None else None
        if events is not None:
            goals = [e for e in events if e.get("EventType") == EventType.GOAL]
            # Only use complete goal streams for assisted/scorer fractions.
            if (f.get("team_a_goals") is not None and f.get("team_b_goals") is not None
                    and len(goals) == f["team_a_goals"] + f["team_b_goals"]):
                row["event_goals"] = len(goals)
                row["scorer_goals"] = sum(not e.get("IsOwnGoal") for e in goals)
                row["assisted_goals"] = min(len(goals), sum(e.get("EventType") == EventType.ASSIST for e in events))
        out.append(row)
    complete_goals = {(f["season_id"], f["id"]) for f in out if "event_goals" in f}
    apps = []
    for a in appearances:
        if a.get("source", "reconstructed") != "reconstructed" or a.get("appearance_status") == "rejected":
            continue
        result = raw.get((a["season_id"], a["fixture_id"]))
        if result is not None and result.get("GameEvents") is None:
            result = None  # missing stream is not evidence of zero events
        # Component goal points cannot be inverted with a retrospectively recorded position.
        events = appearance_events(a if result is not None else {**a, "position_code": None}, result)
        events["goals_quality"] = "raw_events" if result is not None else "position_independent_components_only"
        if result is not None and (a["season_id"], a["fixture_id"]) not in complete_goals:
            events["goals"] = events["own_goals"] = None
            events["goals_quality"] = "incomplete_or_unvalidated_goal_stream"
        for key, event_type, component, value in (
            ("penalties_caused", EventType.PENALTY_CAUSED, "CausedPenalty", rules.PENALTY_CAUSED_POINTS),
            ("penalties_won", EventType.PENALTY_WON, "FailedForPenalty", rules.PENALTY_WON_POINTS),
        ):
            points = (a.get("components") or {}).get(component)
            events[key] = (sum(e.get("PlayerId") == a["player_id"] and e.get("EventType") == event_type
                               for e in result.get("GameEvents") or ()) if result is not None else
                           points // value if isinstance(points, int) and points % value == 0 and points // value >= 0 else None)
        apps.append({k: a.get(k) for k in ("season_id", "round_id", "fixture_id", "player_id", "team_id",
                                           "minutes", "started", "position_code", "appearance_status", "issues", "match_issues")}
                    | {"events": events})
    return out, apps
