"""Decide which Sport5 players are on UEFA's official Champions League registration lists (List A or List B).

Pure computation over local snapshots (no network, no database):
- the official squad snapshot (one list per club, UEFA player ids, List A/B, captured from uefa.com);
- 365Scores squads in Hebrew and in English (same 365Scores player id in both);
- the UEFA portrait mapping (Sport5 id -> UEFA Fantasy id, matched earlier by name and season statistics).

Positive evidence, strongest first; any one of them keeps a player, provided they do not point at different
official players:
1. `uefa_id`: the player's UEFA Fantasy id is on the official list of the same club. UEFA Fantasy and official
   ids usually agree but not always (Odin Bjørtuft: 250187215 vs 250134063), so a Fantasy id that is *absent*
   from the lists is never taken as proof on its own.
2. `english_bridge`: Sport5 Hebrew name -> 365Scores Hebrew name (same club) -> the same 365Scores id's English
   name -> an official Latin name at the same club.
3. `hebrew_name`: a whole-name Hebrew -> Latin match (>= 0.9) against the official roster of the club; never
   enough against negative evidence (Hebrew drops vowels: "אולי ווטקינס" looks like "Clay Atkins").
Shirt numbers and positions only ever support a link. A surname alone, a shirt number alone or a one-word name
alone never makes a match. Everything without positive evidence is a deletion candidate, with its reason kept.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from app.ingestion.uefa_portraits import SeasonLine, Sport5Player, UefaPlayer, hebrew_skeleton, match_players, name_scores, skeleton_similarity

Decision = Literal["KEEP", "DELETE_CANDIDATE"]
Reason = Literal["registered", "confirmed_not_registered", "unresolved_identity", "conflicting_evidence", "duplicate_record", "other"]
_NO_STATS = SeasonLine(None, None, None, None, None)
SIMILAR_OFFICIAL_NAME = 0.6  # Hebrew->Latin similarity that makes an absent Fantasy id inconclusive
HEBREW_NAME_MIN = 0.9  # a direct Hebrew->Latin match is the weakest method: whole name, near-certain only


# ── Inputs ──────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class OfficialPlayer:
    uefa_id: str
    name: str
    list: Literal["A", "B"]
    team_id: int  # Sport5 team id of the club
    club: str
    url: str


@dataclass(frozen=True)
class S365Player:
    id: int
    name_he: str
    name_en: str
    team_id: int  # Sport5 team id
    position_code: int | None
    shirt: int | None


def clean_official_name(name: str) -> str:
    """The squad page repeats a short form after the full name ("Lautaro Martínez L.", "Jude Bellingham Ju. Bellingham")."""
    t = name.split()
    while len(t) > 2 and (t[-1].endswith(".") or t[-1].lower() in [x.lower() for x in t[:-1]]):
        t = t[:-1]
    return " ".join(t)


def load_official(snapshot: Mapping[str, Any]) -> dict[str, OfficialPlayer]:
    out = {}
    for s in snapshot["squads"].values():
        for p in s["players"]:
            out[str(p["uefa_id"])] = OfficialPlayer(str(p["uefa_id"]), clean_official_name(p["name"]), p["list"],
                                                    int(s["sport5_team_id"]), s["club"], s["url"])
    return out


def map_clubs(names: Mapping[str, str], teams: Mapping[int, str]) -> dict[str, int]:
    """Third-party club (Hebrew name) -> Sport5 team id; every club must match exactly one team unmistakably."""
    out = {}
    for key, name in names.items():
        ranked = sorted(((skeleton_similarity(hebrew_skeleton(name), hebrew_skeleton(n)), tid) for tid, n in teams.items()), reverse=True)
        if not ranked or ranked[0][0] < 1.0 or (len(ranked) > 1 and ranked[1][0] >= 0.85):
            raise ValueError(f"club {name!r} does not map to exactly one Sport5 team")
        out[key] = ranked[0][1]
    if len(set(out.values())) != len(out):
        raise ValueError("two clubs map to one Sport5 team")
    return out


def load_365(hebrew: Mapping[str, Any], english: Mapping[str, Any], teams: Mapping[int, str]) -> dict[int, S365Player]:
    """Players (staff excluded) present in both snapshots under the same 365Scores id, club, position and number."""
    clubs = map_clubs({cid: s["club"] for cid, s in hebrew["squads"].items()}, teams)
    en = {a["id"]: a for s in english["squads"].values() for a in s["athletes"]}
    out = {}
    for cid, s in hebrew["squads"].items():
        for a in s["athletes"]:
            e = en.get(a["id"])
            if a["position_id"] not in (1, 2, 3, 4) or e is None:
                continue
            if e["position_id"] != a["position_id"] or e.get("jersey") != a.get("jersey"):
                continue  # the two language versions disagree: not the same record
            out[a["id"]] = S365Player(a["id"], a["name"], e["name_en"], clubs[cid], a["position_id"], a.get("jersey"))
    return out


# ── Sport5 -> 365Scores (Hebrew) ────────────────────────────────────────────────────────────────────

def _hnorm(name: str) -> str:
    return re.sub(r"[\s\-\.'`׳’\"]+", "", name or "")


@dataclass(frozen=True)
class Link365:
    s365_id: int
    level: Literal["high", "medium"]
    basis: str
    shirt_agrees: bool


def link_sport5_to_365(players: Iterable[Mapping[str, Any]], s365: Mapping[int, S365Player]) -> tuple[dict[int, Link365], set[int]]:
    """(links, rejected sport5 ids). Same club only; exact Hebrew name = high, whole-name spelling variant = medium,
    a one-word Sport5 name (>= 4 consonants) matching one word = medium. When several Sport5 records claim one
    365Scores player, they stay linked only if they are one person listed twice (same name, all shirts agree);
    otherwise the shirt number may pick exactly one, and the rest are rejected."""
    by_team = defaultdict(list)
    for t in s365.values():
        by_team[t.team_id].append(t)
    players = {p["id"]: p for p in players}
    links: dict[int, Link365] = {}
    for pid, p in sorted(players.items()):
        name = (p.get("name") or "").strip()
        cands = by_team.get(p["team_id"], [])
        exact = [t for t in cands if _hnorm(t.name_he) == _hnorm(name)]
        if len(exact) > 1:
            continue
        if exact:
            t, level, basis = exact[0], "high", "exact Hebrew name"
        else:
            toks = name.split()
            scored = []
            for t in cands:
                whole = skeleton_similarity(hebrew_skeleton(name), hebrew_skeleton(t.name_he))
                one = 0.0
                if len(toks) == 1 and len(hebrew_skeleton(toks[0])) >= 4:
                    one = max((skeleton_similarity(hebrew_skeleton(toks[0]), hebrew_skeleton(w)) for w in t.name_he.split()
                               if len(hebrew_skeleton(w)) >= 4), default=0.0)
                scored.append((max(whole, 0.95 * one), whole, t))
            scored.sort(key=lambda x: (-x[0], x[2].id))
            if not scored or scored[0][0] < 0.9 or (len(scored) > 1 and scored[0][0] - scored[1][0] < 0.15):
                continue
            t, level = scored[0][2], "medium"
            basis = f"Hebrew {'whole-name' if scored[0][1] >= 0.9 else 'one-word'} spelling variant ({scored[0][0]:.2f})"
        links[pid] = Link365(t.id, level, basis, bool(p.get("shirt_number")) and p.get("shirt_number") == t.shirt)
    rejected: set[int] = set()
    claims = defaultdict(list)
    for pid, link in links.items():
        claims[link.s365_id].append(pid)
    for sids in claims.values():
        if len(sids) < 2:
            continue
        same_name = len({hebrew_skeleton(players[s].get("name") or "") for s in sids}) == 1
        agree = [s for s in sids if links[s].shirt_agrees]
        if same_name and len(agree) == len(sids):
            continue
        rejected |= set(sids) - set(agree) if len(agree) == 1 else set(sids)
    for s in rejected:
        links.pop(s, None)
    return links, rejected


# ── English -> official (Latin to Latin) ────────────────────────────────────────────────────────────

def fold(name: str) -> list[str]:
    n = (name or "").replace("ø", "o").replace("Ø", "O").replace("ł", "l").replace("ß", "ss").replace("ı", "i")
    n = "".join(c for c in unicodedata.normalize("NFKD", n) if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z ]+", " ", n).split()


def latin_tier(a: str, b: str) -> str | None:
    """exact > close > contained / variant > one_word; None when the names do not match at all."""
    fa, fb = fold(a), fold(b)
    if not fa or not fb:
        return None
    if fa == fb or sorted(fa) == sorted(fb):
        return "exact"
    ratio = lambda x, y: difflib.SequenceMatcher(None, x, y).ratio()  # noqa: E731
    if ratio(" ".join(fa), " ".join(fb)) >= 0.92 and ratio(fa[0], fb[0]) >= 0.8 and ratio(fa[-1], fb[-1]) >= 0.85:
        return "close"
    shorter, longer = (fa, fb) if len(fa) <= len(fb) else (fb, fa)
    if len(shorter) >= 2 and all(w in longer for w in shorter):
        return "contained"
    if len(fa) >= 2 and len(fb) >= 2 and fa[0][:3] == fb[0][:3] and ratio(fa[-1], fb[-1]) >= 0.85:
        return "variant"
    if len(shorter) == 1 and len(shorter[0]) >= 4 and shorter[0] in longer:
        return "one_word"
    return None


_RANK = {"exact": 3, "close": 2, "contained": 1, "variant": 1, "one_word": 0}


def match_official_latin(name: str, roster: list[OfficialPlayer]) -> tuple[str | None, OfficialPlayer | None, bool]:
    """(tier, player, ambiguous). The best tier must be held by exactly one official player."""
    tiers = [(t, o) for o in roster if (t := latin_tier(name, o.name))]
    if not tiers:
        return None, None, False
    best = max(_RANK[t] for t, _ in tiers)
    top = [(t, o) for t, o in tiers if _RANK[t] == best]
    if len(top) > 1:
        return top[0][0], None, True
    return top[0][0], top[0][1], False


def near_official_latin(name: str, roster: list[OfficialPlayer]) -> bool:
    return any(difflib.SequenceMatcher(None, " ".join(fold(name)), " ".join(fold(o.name))).ratio() >= 0.75 for o in roster)


# ── Decision ───────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Evidence:
    method: str
    uefa_id: str
    level: str
    detail: str


@dataclass
class PlayerDecision:
    player_id: int
    name: str
    team_id: int
    club: str
    decision: Decision
    reason: Reason
    uefa_id: str = ""
    official_name: str = ""
    official_list: str = ""
    method: str = ""
    confidence: str = ""
    evidence: list[str] = field(default_factory=list)
    s365_id: int | None = None
    s365_name_en: str = ""
    duplicate_of: int | None = None


def decide(players: list[Mapping[str, Any]], teams: Mapping[int, str], official: Mapping[str, OfficialPlayer],
           s365: Mapping[int, S365Player], portrait: Mapping[int, Mapping[str, Any]],
           keeper_priority: Mapping[int, tuple] | None = None) -> list[PlayerDecision]:
    """One decision per Sport5 player, deterministic for the same inputs (sorted by player id).

    `keeper_priority` orders duplicate records of one registered player: the record with the highest value is kept.
    """
    roster: dict[int, list[OfficialPlayer]] = defaultdict(list)
    for o in sorted(official.values(), key=lambda o: o.uefa_id):
        roster[o.team_id].append(o)
    players = sorted(players, key=lambda p: p["id"])
    links, rejected = link_sport5_to_365(players, s365)
    off_players = [UefaPlayer(o.uefa_id, (o.name,), o.team_id, None, _NO_STATS, True) for o in official.values()]
    hebrew = {m.sport5_player_id: m for m in match_players(
        [Sport5Player(p["id"], p["team_id"], p.get("name") or "", p.get("position_code"), _NO_STATS) for p in players if p.get("name")],
        off_players, {t: t for t in teams})}

    out: list[PlayerDecision] = []
    for p in players:
        pid, team, name = p["id"], p["team_id"], (p.get("name") or "").strip()
        d = PlayerDecision(pid, name, team, teams.get(team, ""), "DELETE_CANDIDATE", "unresolved_identity")
        pos: list[Evidence] = []
        negative: list[str] = []
        # 1. UEFA id from the portrait mapping (a Fantasy id), only if it is on the official list of this club
        pr = portrait.get(pid)
        if pr:
            o = official.get(str(pr["uefa_player_id"]))
            if o and o.team_id == team:
                pos.append(Evidence("uefa_id", o.uefa_id, "high" if pr.get("confidence") == "name_and_stats" else "medium",
                                    f"UEFA id {o.uefa_id} (portrait mapping, {pr.get('confidence')}) on the official {o.club} list"))
            elif o:
                negative.append(f"UEFA id {o.uefa_id} is registered for {o.club}, not this club")
            else:
                near = max((name_scores(name, (x.name,)).best for x in roster.get(team, [])), default=0.0)
                if near < SIMILAR_OFFICIAL_NAME:
                    negative.append(f"UEFA Fantasy id {pr['uefa_player_id']} is on no official list and no similar name is on the club's list")
        # 2. English bridge
        link = links.get(pid)
        if pid in rejected:
            d.evidence.append("365Scores link rejected: another Sport5 record claims the same player")
        if link:
            t = s365[link.s365_id]
            d.s365_id, d.s365_name_en = t.id, t.name_en
            tier, o, ambiguous = match_official_latin(t.name_en, roster.get(team, []))
            if o is not None:
                strong = link.level == "high" and tier == "exact"
                good = (link.level == "high" and tier in ("close", "contained", "variant")) or (link.level == "medium" and tier in ("exact", "close", "contained"))
                level = "high" if strong or (good and link.shirt_agrees) else "medium" if good else "low"
                if tier == "one_word":
                    level = "medium" if (link.shirt_agrees and link.level == "high") else "low"
                detail = f"Sport5→365Scores {link.level} ({link.basis}); '{t.name_en}' {tier} '{o.name}'"
                if level in ("high", "medium"):
                    pos.append(Evidence("english_bridge", o.uefa_id, level, detail))
                else:
                    d.evidence.append("weak bridge: " + detail)
            elif ambiguous:
                d.evidence.append(f"'{t.name_en}' matches several official players at the club")
            elif len(fold(t.name_en)) >= 2 and not near_official_latin(t.name_en, roster.get(team, [])):
                negative.append(f"365Scores confirms '{t.name_en}' at {t.team_id and teams.get(t.team_id)}; no similar English name on the official list")
        # 3. Hebrew -> Latin whole-name match against the official roster
        # Not used when the identity is already known from the portrait mapping (that id or the bridge decides).
        m = hebrew.get(pid)
        full = max((c.full_name_similarity for c in m.candidates if c.uefa_player_id == m.uefa_player_id), default=0.0) if m else 0.0
        if (m is not None and m.status == "matched" and not pr and official[m.uefa_player_id].team_id == team
                and full >= HEBREW_NAME_MIN and not negative):
            pos.append(Evidence("hebrew_name", m.uefa_player_id, "medium", f"Hebrew→Latin whole-name match ({full}) to '{official[m.uefa_player_id].name}'"))

        ids = {e.uefa_id for e in pos}
        d.evidence += [f"{e.method} [{e.level}]: {e.detail}" for e in pos] + [f"negative: {n}" for n in negative]
        if len(ids) > 1:
            d.reason = "conflicting_evidence"
        elif ids:
            best = max(pos, key=lambda e: ({"high": 2, "medium": 1}[e.level], -["uefa_id", "english_bridge", "hebrew_name"].index(e.method)))
            o = official[best.uefa_id]
            d.decision, d.reason = "KEEP", "registered"
            d.uefa_id, d.official_name, d.official_list, d.method, d.confidence = o.uefa_id, o.name, o.list, best.method, best.level
        elif negative:
            d.reason = "confirmed_not_registered"
        out.append(d)

    # Several Sport5 ids kept for one official player: the same name spelled alike is one person listed twice
    # (keep one, flag the rest as duplicates); different spellings ("אלאן לואיס" / "אלאן אליאס") may be two people,
    # so none of them is a positive match.
    by_uefa = defaultdict(list)
    for d in out:
        if d.decision == "KEEP":
            by_uefa[d.uefa_id].append(d)
    prio = keeper_priority or {}
    for group in by_uefa.values():
        if len(group) < 2:
            continue
        names = [_hnorm(d.name) for d in group]
        alike = all(difflib.SequenceMatcher(None, a, b).ratio() >= 0.8 for a in names for b in names)
        if not alike:
            for d in group:
                d.decision, d.reason = "DELETE_CANDIDATE", "conflicting_evidence"
                d.evidence.append("other Sport5 records with a different name match the same official player: "
                                  + ", ".join(str(x.player_id) for x in group if x is not d))
            continue
        keeper = max(group, key=lambda d: (prio.get(d.player_id, ()), -d.player_id))
        for d in group:
            if d is not keeper:
                d.decision, d.reason, d.duplicate_of = "DELETE_CANDIDATE", "duplicate_record", keeper.player_id
                d.evidence.append(f"same official player as Sport5 {keeper.player_id}, which is kept")
    return out
