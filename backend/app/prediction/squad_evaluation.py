"""Read-only legal-squad evaluation of frozen predictions (see app.prediction.squad_optimizer).

For each model in a freeze, the optimizer builds the best legal squad from the model's frozen predictions,
then the squad is scored with the round's verified results (bonus-free, with automatic substitutions).
Populations:
- common: players with a valid frozen position, price and club and a valid prediction from every model
  (the primary, like-for-like comparison);
- own: the same, but requiring only the model's own prediction (secondary).
The candidate pool is the freeze's eligible population: the players selectable before the deadline, as frozen.
Baseline policy: availability flags are not exclusions. The optional experimental policy `availability_gate_v1`
(`app.prediction.availability_gate`) bars Sport5-flagged unavailable players from the starting XI only, using the
frozen pre-deadline snapshot; `compare_policies` runs both side by side on identical inputs.
Nothing is written; the freeze and the database are not modified.
"""
from __future__ import annotations

import math
from collections import Counter
from datetime import datetime

from app.prediction.availability_gate import BASELINE, POLICIES, POLICY as GATE_POLICY, barred_ids, starter_exclusions
from app.prediction.squad_optimizer import (
    POLICY_VERSION, POSITIONS, Candidate, Outcome, SquadInfeasible, SquadRules, check_squad, expected_substitute_contribution,
    formation_scan, hindsight_optimum, legal_formations, optimize_squad, resolve_round_rules, rules_for_round, score_squad,
)

POSITION_CODES = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}


def frozen_pool(payload: dict) -> tuple[dict[int, dict], dict[str, int]]:
    """Eligible frozen rows that have a valid position, price and club; plus counts of the rest."""
    pool, dropped = {}, {"no_position": 0, "no_price": 0, "no_club": 0}
    for row in payload["population"]["eligible_rows"]:
        if row.get("position_code") not in POSITION_CODES:
            dropped["no_position"] += 1
        elif row.get("price") is None or not row["price"] > 0:
            dropped["no_price"] += 1
        elif row.get("team_id") is None:
            dropped["no_club"] += 1
        else:
            pool[row["player_id"]] = row
    return pool, dropped


def valid_predictions(block: dict) -> dict[int, dict]:
    """A model's usable predictions: not abstained and finite. Missing ones are left out, never zero."""
    out = {}
    for r in block["predictions"]:
        v = r.get("expected_points")
        if not r.get("abstained") and v is not None and math.isfinite(v):
            out[r["player_id"]] = r
    return out


def outcomes_from_targets(targets: dict[int, dict]) -> dict[int, Outcome]:
    out = {}
    for pid, t in targets.items():
        appeared = t.get("appeared")
        out[pid] = Outcome(None if appeared is None else bool(appeared), t.get("target_points") if appeared else None)
    return out


def _candidates(pool: dict[int, dict], preds: dict[int, dict], ids) -> list[Candidate]:
    return [Candidate(pid, POSITION_CODES[pool[pid]["position_code"]], int(pool[pid]["price"]), pool[pid]["team_id"],
                      float(preds[pid]["expected_points"])) for pid in sorted(ids)]


def _lines(squad, pool, preds, outcomes, names, clubs) -> list[dict]:
    starters = {pid for v in squad.starters.values() for pid in v}
    rows = []
    for pid in squad.player_ids():
        o = outcomes.get(pid)
        rows.append({"player_id": pid, "name": names.get(pid), "club_id": pool[pid]["team_id"], "club": clubs.get(pool[pid]["team_id"]),
                     "position": POSITION_CODES[pool[pid]["position_code"]], "price": int(pool[pid]["price"]),
                     "role": "starter" if pid in starters else "substitute",
                     "captain": pid == squad.captain_id, "vice_captain": pid == squad.vice_captain_id,
                     "predicted": None if preds is None else preds[pid]["expected_points"],
                     "played": None if o is None else o.played, "actual_points": None if o is None else o.points,
                     "injured_status_code": pool[pid].get("injured_status_code"),
                     "expelled_status_code": pool[pid].get("expelled_status_code"),
                     "missing_status_code": pool[pid].get("missing_status_code")})
    return rows


def _policy_name(policy: str) -> str:
    return POLICY_VERSION if policy == BASELINE else f"{POLICY_VERSION}+{policy}"


def _model_squad(name, ids, pool, preds, outcomes, rules, names, clubs, hindsight, policy=BASELINE, barred=frozenset()) -> dict:
    cands = _candidates(pool, preds, ids)
    try:
        squad = optimize_squad(cands, rules, not_starters=barred, policy=_policy_name(policy))
    except SquadInfeasible as exc:
        return {"model": name, "status": "infeasible", "reason": str(exc), "candidates": len(cands)}
    score = score_squad(squad, outcomes)
    appearance = {pid: (preds[pid].get("appearance_probability"), preds[pid].get("points_given_appearance"))
                  for pid in squad.player_ids()}
    expected_sub = expected_substitute_contribution(squad, appearance)
    actual = score["actual_bonus_free_squad_points"]
    best = hindsight["score"]["actual_bonus_free_squad_points"]
    return {
        "model": name, "status": "ok", "candidates": len(cands), "squad": squad.as_dict(),
        "players": _lines(squad, pool, preds, outcomes, names, clubs),
        "predicted_starting_xi": squad.predicted_starting_xi,
        "predicted_bonus_free_squad_points": squad.predicted_starting_xi,
        "bench_policy_value": squad.predicted_bench,
        "expected_substitute_contribution_diagnostic": expected_sub,
        "actual_starting_xi": score["actual_starting_xi"],
        "actual_substitute_contribution": score["actual_substitute_contribution"],
        "actual_bonus_free_squad_points": actual, "score_status": score["status"], "missing_outcomes": score["missing"],
        "substitutions": score["substitutions"],
        "regret": best - actual if hindsight["exact"] and actual is not None else None,
    }


def formation_validation(cands: list[Candidate], pool, preds, outcomes, rules, names, clubs,
                         policy=BASELINE, barred=frozenset()) -> dict:
    """Seven fixed-formation optima next to the free optimum, selected from predictions only. Actual points are
    attached afterwards as an ex-post diagnostic and never influence any selection."""
    scan = formation_scan(cands, rules, not_starters=barred, policy=_policy_name(policy))
    rows = []
    for name, v in scan["formations"].items():
        sq = v["squad"]
        actual = score_squad(sq, outcomes)["actual_bonus_free_squad_points"] if sq is not None else None
        rows.append({"formation": name, "feasible": v["feasible"], "status": v["status"],
                     "predicted_starting_xi": v["predicted_starting_xi"], "difference_from_best": v["difference_from_best"],
                     "predicted_bench": v["predicted_bench"], "cost": v["cost"], "tied_best": name in scan["tied_formations"],
                     "actual_bonus_free_squad_points_ex_post": actual,
                     "squad": None if sq is None else sq.as_dict(),
                     "players": None if sq is None else _lines(sq, pool, preds, outcomes, names, clubs)})
    free = scan["free"]
    return {"free_formation": free.formation, "free_predicted_starting_xi": free.predicted_starting_xi,
            "best_predicted_starting_xi": scan["best_predicted_starting_xi"], "tolerance": scan["tolerance"],
            "tied_formations": scan["tied_formations"], "runner_up_gap": scan["runner_up_gap"],
            "consistent": scan["consistent"], "verdict": scan["verdict"], "formations": rows}


def _hindsight(ids, pool, outcomes, rules, names, clubs) -> dict:
    cands = [Candidate(pid, POSITION_CODES[pool[pid]["position_code"]], int(pool[pid]["price"]), pool[pid]["team_id"], 0.0)
             for pid in sorted(ids)]
    squad, info = hindsight_optimum(cands, outcomes, rules)
    return {"squad": squad.as_dict(), "players": _lines(squad, pool, None, outcomes, names, clubs),
            "score": info["score"], "upper_bound": info["upper_bound"], "exact": info["exact"],
            "excluded_unknown_outcomes": info["excluded_unknown_outcomes"], "candidates": len(cands)}


def compare_squads(payload: dict, targets: dict[int, dict], rules: SquadRules,
                   names: dict[int, str] | None = None, clubs: dict[int, str] | None = None, policy: str = BASELINE) -> dict:
    """Pure: optimize and score one squad per model on the common and own populations (payload is not modified).
    `policy` is the baseline or `availability_gate_v1` (same candidates, rules and scoring; see the module doc)."""
    if policy not in POLICIES:
        raise ValueError(f"unknown selection policy {policy!r}")
    names, clubs = names or {}, clubs or {}
    pool, dropped = frozen_pool(payload)
    gate = starter_exclusions(payload, pool) if policy == GATE_POLICY else None
    preds = {name: valid_predictions(block) for name, block in sorted(payload["models"].items())}
    outcomes = outcomes_from_targets({pid: t for pid, t in targets.items() if pid in pool})
    common_ids = set(pool).intersection(*(set(p) for p in preds.values())) if preds else set()
    hindsight_cache: dict[frozenset, dict] = {}

    def hindsight_for(ids) -> dict:
        key = frozenset(ids)
        if key not in hindsight_cache:
            hindsight_cache[key] = _hindsight(ids, pool, outcomes, rules, names, clubs)
        return hindsight_cache[key]

    populations = {}
    for scope in ("common", "own"):
        models = {}
        for name, pm in preds.items():
            ids = common_ids if scope == "common" else set(pool) & set(pm)
            barred = barred_ids(gate, ids)
            models[name] = _model_squad(name, ids, pool, pm, outcomes, rules, names, clubs, hindsight_for(ids), policy, barred)
            models[name]["barred_from_starting_xi"] = len(barred)
            if models[name]["status"] == "ok":
                models[name]["formation_validation"] = formation_validation(
                    _candidates(pool, pm, ids), pool, pm, outcomes, rules, names, clubs, policy, barred)
            models[name]["coverage"] = {"candidates": len(ids), "pool": len(pool),
                                        "by_position": {p: sum(POSITION_CODES[pool[i]["position_code"]] == p for i in ids) for p in POSITIONS}}
        ok = [m for m in models.values() if m["status"] == "ok"]
        ranking = sorted(ok, key=lambda m: (-(m["actual_bonus_free_squad_points"] if m["actual_bonus_free_squad_points"] is not None else -math.inf), m["model"]))
        overlap = {}
        for i, a in enumerate(ok):
            for b in ok[i + 1:]:
                overlap[f"{a['model']}|{b['model']}"] = {"squad": len(_ids(a) & _ids(b)), "starting_xi": len(_xi(a) & _xi(b))}
        populations[scope] = {
            "models": models,
            "ranking": [{"model": m["model"], "actual_bonus_free_squad_points": m["actual_bonus_free_squad_points"],
                         "actual_starting_xi": m["actual_starting_xi"], "actual_substitute_contribution": m["actual_substitute_contribution"],
                         "predicted_starting_xi": m["predicted_starting_xi"], "regret": m["regret"]} for m in ranking],
            "overlap": overlap,
            "hindsight": {name: hindsight_for(common_ids if scope == "common" else set(pool) & set(pm))["score"]["actual_bonus_free_squad_points"]
                          for name, pm in preds.items()},
        }
    return {
        "season_id": payload["season_id"], "round_id": payload["round_id"], "round_index": payload.get("round_index"),
        "selection_policy": _policy_name(policy),
        "availability_gate": None if gate is None else {
            **{k: v for k, v in gate.items() if k != "barred"},
            "barred": [{"player_id": pid, "name": names.get(pid), "reasons": why,
                        "position": POSITION_CODES[pool[pid]["position_code"]], "in_common_population": pid in common_ids}
                       for pid, why in sorted(gate["barred"].items())]},
        "rules": rules.as_dict(), "objective": "ordinary predicted points of the starting XI; no captain multiplier, no chips",
        "bench_policy": "with the XI optimum held, maximize the substitutes' predicted points (same for every model); "
                        "expected substitute contribution is only a diagnostic for models with appearance probabilities",
        "pool": {"eligible": len(payload["population"]["eligible_rows"]), "usable": len(pool), "dropped": dropped,
                 "common": len(common_ids), "with_actual_outcome": sum(1 for pid in pool if pid in outcomes)},
        "populations": populations,
        "hindsight_squads": {"common": hindsight_for(common_ids)},
        "hindsight_formations": _hindsight_formations(common_ids, pool, outcomes, rules),
        "legal_formations": ["-".join(map(str, f)) for f in legal_formations(rules)],
    }


def _hindsight_formations(ids, pool, outcomes, rules) -> dict:
    """Cross-check of the hindsight bound: best legal XI with actual points under each fixed formation."""
    cands = [Candidate(pid, POSITION_CODES[pool[pid]["position_code"]], int(pool[pid]["price"]), pool[pid]["team_id"],
                       float(outcomes[pid].points if outcomes[pid].played else 0))
             for pid in sorted(ids) if pid in outcomes and outcomes[pid].played is not None
             and not (outcomes[pid].played and outcomes[pid].points is None)]
    scan = formation_scan(cands, rules)
    return {"free_formation": scan["free"].formation, "best": scan["best_predicted_starting_xi"],
            "tied_formations": scan["tied_formations"], "consistent": scan["consistent"],
            "by_formation": {k: v["predicted_starting_xi"] for k, v in scan["formations"].items()}}


def policy_difference(baseline: dict, experimental: dict, scope: str = "common") -> dict:
    """Per model: what the experimental policy changed relative to the baseline on identical inputs. Pure."""
    gate = experimental.get("availability_gate") or {}
    barred = {b["player_id"]: b["reasons"] for b in gate.get("barred", [])}
    out = {}
    for name, b in baseline["populations"][scope]["models"].items():
        e = experimental["populations"][scope]["models"][name]
        if b["status"] != "ok" or e["status"] != "ok":
            out[name] = {"baseline_status": b["status"], "experimental_status": e["status"],
                         "experimental_reason": e.get("reason")}
            continue
        bx, ex = _xi(b), _xi(e)
        line = {p["player_id"]: p for p in b["players"] + e["players"]}
        avoided = sorted(pid for pid in bx - ex if pid in barred)
        out[name] = {
            "baseline": {"formation": b["squad"]["formation"], "predicted_starting_xi": b["predicted_starting_xi"],
                         "actual_starting_xi": b["actual_starting_xi"], "substitutions": b["substitutions"],
                         "actual_bonus_free_squad_points": b["actual_bonus_free_squad_points"], "cost": b["squad"]["cost"]},
            "experimental": {"formation": e["squad"]["formation"], "predicted_starting_xi": e["predicted_starting_xi"],
                             "actual_starting_xi": e["actual_starting_xi"], "substitutions": e["substitutions"],
                             "actual_bonus_free_squad_points": e["actual_bonus_free_squad_points"], "cost": e["squad"]["cost"]},
            "starters_out": [_brief(line[pid], barred.get(pid)) for pid in sorted(bx - ex)],
            "starters_in": [_brief(line[pid], None) for pid in sorted(ex - bx)],
            "squad_changed": _ids(b) != _ids(e),
            "barred_starters_avoided": len(avoided),
            "avoided_reasons": dict(Counter(r for pid in avoided for r in barred[pid])),
            "barred_players_on_experimental_bench": sorted(pid for pid in _ids(e) - ex if pid in barred),
            "delta_predicted_starting_xi": e["predicted_starting_xi"] - b["predicted_starting_xi"],
            "delta_actual_bonus_free_squad_points": (None if None in (e["actual_bonus_free_squad_points"], b["actual_bonus_free_squad_points"])
                                                     else e["actual_bonus_free_squad_points"] - b["actual_bonus_free_squad_points"]),
        }
    return out


def _brief(p: dict, reasons) -> dict:
    return {"player_id": p["player_id"], "name": p["name"], "position": p["position"], "predicted": p["predicted"],
            "played": p["played"], "actual_points": p["actual_points"], "gate_reasons": reasons}


def compare_policies(payload: dict, targets: dict[int, dict], rules: SquadRules,
                     names: dict[int, str] | None = None, clubs: dict[int, str] | None = None) -> dict:
    """Baseline and `availability_gate_v1` side by side on identical frozen inputs. Pure."""
    base = compare_squads(payload, targets, rules, names, clubs, BASELINE)
    gated = compare_squads(payload, targets, rules, names, clubs, GATE_POLICY)
    return {"baseline": base, "experimental": gated,
            "difference": {scope: policy_difference(base, gated, scope) for scope in ("common", "own")},
            "note": "retrospective development diagnostic on matchdays that motivated the policy; not validation"}


def _ids(m: dict) -> set[int]:
    return {p["player_id"] for p in m["players"]}


def _xi(m: dict) -> set[int]:
    return {p["player_id"] for p in m["players"] if p["role"] == "starter"}


async def evaluate_freeze_squads(repo, document: dict, now: datetime, stage=None, budget=None, policy: str = BASELINE) -> dict:
    """Read-only: rules from the verified stage (or an explicit stage/budget, see `resolve_round_rules`), verified
    results built in memory, then `compare_squads` (baseline) or `compare_policies` (baseline next to the
    experimental policy)."""
    from app.prediction.freeze import frozen_round_targets

    payload = document["payload"]
    season = await repo.document("seasons", {"id": payload["season_id"]})
    season_budget = ((season or {}).get("rules") or {}).get("starting_budget")
    rules = resolve_round_rules(payload["season_id"], payload["round_id"], season_budget, stage, budget)
    targets = await frozen_round_targets(repo, payload, now)
    pool, _ = frozen_pool(payload)
    players = await repo.players_by_id(payload["season_id"], sorted(pool))
    teams = await repo.teams(payload["season_id"])
    names, club_names = {pid: p.name for pid, p in players.items()}, {t.id: t.name for t in teams}
    if policy == BASELINE:
        report = compare_squads(payload, targets, rules, names, club_names)
    elif policy in POLICIES:
        report = compare_policies(payload, targets, rules, names, club_names)
    else:
        raise ValueError(f"unknown selection policy {policy!r}")
    report["freeze_payload_sha256"] = document.get("payload_sha256")
    for part in ("baseline", "experimental"):
        if part in report:
            report[part]["freeze_payload_sha256"] = document.get("payload_sha256")
    return report


__all__ = ["compare_squads", "compare_policies", "policy_difference", "evaluate_freeze_squads", "frozen_pool", "valid_predictions", "outcomes_from_targets", "check_squad"]
