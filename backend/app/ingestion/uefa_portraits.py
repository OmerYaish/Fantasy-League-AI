"""Match UEFA Fantasy players to Sport5 players, to show UEFA portraits locally.

Pure computation, no network. Sport5 names players in Hebrew and UEFA in Latin script, and neither feed
carries a shared player id, shirt number or birth date, so a match needs the same club (through the
curated Sport5-to-UEFA club mapping) plus a phonetic name match, corroborated by season statistics and
position. A player whose identity is not clear is reported as ambiguous or unmatched and gets no
portrait: a missing portrait falls back to the Sport5 photo, a wrong one shows the wrong face.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

# ── Phonetic skeletons ─────────────────────────────────────────────────────────────────────────────
# Both scripts are reduced to consonant classes; vowels and the Hebrew letters used as vowels
# (א ה ו י ע) are dropped. J stands for the soft g/j/ch/zh sounds Hebrew writes with a geresh.

_GERESH = "׳'`’"
_HEBREW = {
    "ב": "B", "ג": "G", "ד": "D", "ז": "Z", "ח": "K", "ט": "T", "כ": "K", "ך": "K", "ל": "L", "מ": "M",
    "ם": "M", "נ": "N", "ן": "N", "ס": "S", "פ": "P", "ף": "P", "צ": "Z", "ץ": "Z", "ק": "K", "ר": "R",
    "ש": "S", "ת": "T",
}
_HEBREW_WITH_GERESH = {"ג": "J", "ז": "J", "צ": "J", "ץ": "J", "ת": "T"}

_LATIN_FOLD = str.maketrans({"ø": "o", "æ": "ae", "œ": "oe", "ß": "ss", "ł": "l", "đ": "d", "ı": "i", "ð": "d", "þ": "th"})
_LATIN_DIGRAPHS = (
    ("sch", "S"), ("tch", "J"), ("dzh", "J"), ("sh", "S"), ("ch", "J"), ("zh", "J"), ("dj", "J"), ("dz", "J"),
    ("ph", "P"), ("th", "T"), ("ck", "K"), ("kh", "K"), ("qu", "K"), ("tz", "Z"), ("ts", "Z"), ("gh", "G"),
)
_LATIN_SINGLE = {
    "b": "B", "d": "D", "f": "P", "j": "J", "k": "K", "l": "L", "m": "M", "n": "N", "p": "P", "q": "K",
    "r": "R", "s": "S", "t": "T", "v": "V", "w": "V", "x": "KS", "z": "Z",
}
_VOWELS = set("aeiouy")


def _emit(out: list[str], cls: str, adjacent: bool) -> None:
    """Append a class; a doubled Latin letter (same class right after it, no vowel between) counts once."""
    if not (adjacent and out and out[-1] == cls):
        out.append(cls)


def hebrew_skeleton(name: str) -> str:
    """Hebrew is written without vowels, so two equal letters side by side are two sounds ("ששקו", Šeško)."""
    out: list[str] = []
    for i, ch in enumerate(name):
        geresh = i + 1 < len(name) and name[i + 1] in _GERESH
        cls = _HEBREW_WITH_GERESH[ch] if geresh and ch in _HEBREW_WITH_GERESH else _HEBREW.get(ch)
        if cls:
            out.append(cls)
    return "".join(out)


def latin_skeleton(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name.lower().replace("ç", "s").translate(_LATIN_FOLD))
    text = re.sub(r"[^a-z]", "", "".join(ch for ch in folded if not unicodedata.combining(ch)))
    out: list[str] = []
    adjacent = False  # the previous source letter was a consonant
    i = 0
    while i < len(text):
        for digraph, cls in _LATIN_DIGRAPHS:
            if text.startswith(digraph, i):
                _emit(out, cls, adjacent)
                adjacent = True
                i += len(digraph)
                break
        else:
            ch = text[i]
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if ch == "c":
                cls = "S" if nxt in "eiy" else "K"
            elif ch == "g":
                cls = "J" if nxt in "ei" else "G"
            else:
                cls = _LATIN_SINGLE.get(ch)  # vowels and h are dropped
            if cls:
                _emit(out, cls, adjacent)
            adjacent = cls is not None
            i += 1
    return "".join(out)


# Substitutions between classes that the two scripts commonly swap cost little.
_NEAR = {frozenset(p) for p in ("KG", "KJ", "GJ", "SZ", "JZ", "BV", "BP", "PV", "TD", "SJ")}
_CHEAP_DELETE = {"V": 0.3, "K": 0.6, "S": 0.6}  # w/v written with a dropped ו; k and s in x/ks clusters


def _distance(a: str, b: str) -> float:
    prev = [0.0]
    for ch in b:
        prev.append(prev[-1] + _CHEAP_DELETE.get(ch, 1.0))
    for ca in a:
        cur = [prev[0] + _CHEAP_DELETE.get(ca, 1.0)]
        for j, cb in enumerate(b, 1):
            sub = 0.0 if ca == cb else 0.4 if frozenset((ca, cb)) in _NEAR else 1.0
            cur.append(min(prev[j] + _CHEAP_DELETE.get(ca, 1.0), cur[j - 1] + _CHEAP_DELETE.get(cb, 1.0), prev[j - 1] + sub))
        prev = cur
    return prev[-1]


def skeleton_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return max(0.0, 1.0 - _distance(a, b) / max(len(a), len(b)))


@dataclass(frozen=True)
class NameScore:
    best: float  # whole name, surname to surname, or one-word name to any word
    full: float  # whole name to whole name only
    one_word: bool  # either side is a single word ("Pedri", "Vinícius")


def name_scores(hebrew_name: str, latin_names: Iterable[str]) -> NameScore:
    """Similarity between the Hebrew name and the Latin forms.

    A surname-only or one-word match counts slightly less than a whole-name match, and a very short
    skeleton (two classes or fewer) never counts on its own.
    """
    heb_tokens = [t for t in re.split(r"[\s\-]+", hebrew_name.strip()) if hebrew_skeleton(t)]
    if not heb_tokens:
        return NameScore(0.0, 0.0, False)
    heb_full = hebrew_skeleton("".join(heb_tokens))
    heb_last = hebrew_skeleton(heb_tokens[-1])
    best = full = 0.0
    one_word = len(heb_tokens) == 1
    for latin in latin_names:
        lat_tokens = [t for t in re.split(r"[\s\-\.]+", latin.strip()) if latin_skeleton(t)]
        if not lat_tokens:
            continue
        whole = skeleton_similarity(heb_full, latin_skeleton("".join(lat_tokens)))
        full, best = max(full, whole), max(best, whole)
        one_word = one_word or len(lat_tokens) == 1
        lat_last = latin_skeleton(lat_tokens[-1])
        if len(heb_last) > 2 and len(lat_last) > 2:
            best = max(best, 0.92 * skeleton_similarity(heb_last, lat_last))
        # A one-word name on either side ("Vinícius", "Casemiro") is compared with each word of the other.
        if len(heb_tokens) == 1 or len(lat_tokens) == 1:
            for h in heb_tokens:
                for lt in lat_tokens:
                    hs, ls = hebrew_skeleton(h), latin_skeleton(lt)
                    if len(hs) > 2 and len(ls) > 2:
                        best = max(best, 0.92 * skeleton_similarity(hs, ls))
    return NameScore(round(best, 3), round(full, 3), one_word)


def name_similarity(hebrew_name: str, latin_names: Iterable[str]) -> float:
    return name_scores(hebrew_name, latin_names).best


# ── Inputs ─────────────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class SeasonLine:
    """Season-to-date counts both games publish."""

    minutes: int | None
    goals: int | None
    assists: int | None
    yellow_cards: int | None
    red_cards: int | None


@dataclass(frozen=True)
class Sport5Player:
    id: int
    team_id: int
    name: str
    position_code: int | None
    stats: SeasonLine


@dataclass(frozen=True)
class UefaPlayer:
    id: str
    names: tuple[str, ...]
    club_id: int
    position_code: int | None
    stats: SeasonLine
    active: bool


def parse_uefa_players(feed: Mapping[str, Any]) -> list[UefaPlayer]:
    """`players_{tour}_{lang}_{matchday}.json` -> players. `skill` 1-4 is GK, DEF, MID, FWD like Sport5's codes."""
    players = []
    for raw in feed["data"]["value"]["playerList"]:
        names = tuple(dict.fromkeys(n for n in (raw.get("latinName"), raw.get("pFName"), raw.get("pDName")) if n))
        players.append(UefaPlayer(
            id=str(raw["id"]),
            names=names,
            club_id=int(raw["tId"]),
            position_code=raw.get("skill"),
            stats=SeasonLine(raw.get("minsPlyd"), raw.get("gS"), raw.get("assist"), raw.get("yC"), raw.get("rC")),
            active=raw.get("isActive") == 1,
        ))
    return players


def current_matchday(fixtures_feed: Mapping[str, Any]) -> int:
    """The matchday the UEFA game marks as current (`mdIsCurrent == 1`)."""
    current = [md["mdId"] for md in fixtures_feed["data"]["value"] if md.get("mdIsCurrent") == 1]
    if len(current) != 1:
        raise ValueError(f"expected exactly one current matchday, found {current}")
    return int(current[0])


def portrait_url(template: str, uefa_player_id: str, version: str | float | None) -> str:
    """`END_POINT_PLAYER_IMAGE` from UEFA's web config + `{id}.jpg`, with the config's `imgVersion`."""
    url = f"{template.rstrip('/')}/{uefa_player_id}.jpg"
    return f"{url}?v={version}" if version not in (None, "") else url


# ── Matching ───────────────────────────────────────────────────────────────────────────────────────

NAME_ONLY_MIN = 0.8  # name alone (whole name, or a one-word name), no statistics to corroborate
CORROBORATED_MIN = 0.62  # name plus agreeing statistics with minutes played, same position
MARGIN = 0.15  # the runner-up's name must trail by this much
CONSIDERED_MIN = 0.6  # below this a candidate is not a plausible name match at all

Confidence = Literal["name_and_stats", "name"]
Status = Literal["matched", "ambiguous", "unmatched"]


def stats_agree(a: SeasonLine, b: SeasonLine) -> bool | None:
    """True when both sides played and the lines agree, False on a clear contradiction, None otherwise.

    The two games count slightly differently (UEFA's minutes run up to ~25 higher or lower over a few
    matches, assists and second yellows are credited differently), so agreement allows small gaps while
    a contradiction needs a gap no counting difference explains.
    """
    if a.minutes is None or b.minutes is None or (a.minutes == 0 and b.minutes == 0):
        return None
    hi, lo = max(a.minutes, b.minutes), min(a.minutes, b.minutes)
    goal_gap = abs((a.goals or 0) - (b.goals or 0))
    if (lo == 0 and hi >= 45) or hi - lo > max(90, 0.5 * hi) or goal_gap >= 2:
        return False
    if lo > 0 and hi - lo <= max(30, 0.15 * hi) and goal_gap == 0 and abs((a.assists or 0) - (b.assists or 0)) <= 1:
        return True
    return None


@dataclass
class Candidate:
    uefa_player_id: str
    uefa_name: str
    name_similarity: float
    stats_agree: bool | None
    same_position: bool
    full_name_similarity: float = 0.0
    one_word: bool = False


@dataclass
class PlayerMatch:
    sport5_player_id: int
    sport5_name: str
    sport5_team_id: int
    status: Status
    reason: str
    uefa_player_id: str | None = None
    uefa_name: str | None = None
    confidence: Confidence | None = None
    name_similarity: float | None = None
    candidates: list[Candidate] = field(default_factory=list)


def _decide(p: Sport5Player, ranked: list[Candidate]) -> PlayerMatch:
    base = dict(sport5_player_id=p.id, sport5_name=p.name, sport5_team_id=p.team_id)
    plausible = [c for c in ranked if c.name_similarity >= CONSIDERED_MIN]
    if not plausible:
        return PlayerMatch(**base, status="unmatched", reason="no UEFA player at the club with a similar name",
                           candidates=ranked[:2])
    best = plausible[0]
    close = [c for c in plausible if best.name_similarity - c.name_similarity < MARGIN]
    agreeing = [c for c in close if c.stats_agree]
    if len(close) > 1 and len(agreeing) == 1 and agreeing[0].same_position and agreeing[0].name_similarity >= CORROBORATED_MIN:
        # Near-identical names (a duplicate UEFA entry, "Antony"/"Natan"): only one played like this player.
        best = agreeing[0]
        return PlayerMatch(**base, status="matched", reason="similar names at the club; only one with agreeing statistics",
                           uefa_player_id=best.uefa_player_id, uefa_name=best.uefa_name, confidence="name_and_stats",
                           name_similarity=best.name_similarity, candidates=close[:3])
    runner_up = plausible[1].name_similarity if len(plausible) > 1 else 0.0
    # A namesake who shares only the surname ("Joan Martínez" next to "Sergio Martínez") does not compete
    # with a whole-name match that clearly beats it on the whole name.
    runner_up_full = max((c.full_name_similarity for c in plausible[1:]), default=0.0)
    unique = best.name_similarity - runner_up >= MARGIN or (
        best.full_name_similarity >= NAME_ONLY_MIN and best.full_name_similarity - runner_up_full >= MARGIN)
    common = dict(uefa_player_id=best.uefa_player_id, uefa_name=best.uefa_name, name_similarity=best.name_similarity,
                  candidates=plausible[:3])
    if best.stats_agree is False:
        return PlayerMatch(**base, status="ambiguous", reason="closest name, but season statistics disagree", **common)
    if not unique:
        return PlayerMatch(**base, status="ambiguous", reason="several similar names at the club", **common)
    if best.name_similarity >= CORROBORATED_MIN and best.stats_agree and best.same_position:
        return PlayerMatch(**base, status="matched", reason="name, statistics and position agree", confidence="name_and_stats", **common)
    # Without statistics a surname alone is not enough (two Martínez at a club, or a departed player
    # whose namesake joined): the whole name must match, or the player is known by one word.
    whole = best.full_name_similarity >= NAME_ONLY_MIN or (best.one_word and best.name_similarity >= 0.85)
    if whole and (best.same_position or best.full_name_similarity >= 0.9):
        return PlayerMatch(**base, status="matched", reason="strong unique name match", confidence="name", **common)
    return PlayerMatch(**base, status="ambiguous", reason="name not similar enough without corroboration", **common)


def match_players(sport5_players: Iterable[Sport5Player], uefa_players: Iterable[UefaPlayer],
                  uefa_club_of_team: Mapping[int, int]) -> list[PlayerMatch]:
    """Match every Sport5 player to at most one UEFA player of the same club; one UEFA player to at most one Sport5 player.

    A UEFA player claimed by several Sport5 players makes all of those claims ambiguous, unless the
    claimants are one person listed twice by Sport5: same club and the same multi-word Hebrew name up to
    spelling ("קאן אייאן" / "קאהן אייהן"). One-word names are too short to tell apart ("פדרי" / "פדרו").
    """
    by_club: dict[int, list[UefaPlayer]] = {}
    for u in uefa_players:
        by_club.setdefault(u.club_id, []).append(u)

    results: list[PlayerMatch] = []
    for p in sorted(sport5_players, key=lambda x: x.id):
        club = uefa_club_of_team.get(p.team_id)
        if club is None:
            results.append(PlayerMatch(p.id, p.name, p.team_id, "unmatched", "club has no UEFA mapping"))
            continue
        ranked = []
        for u in by_club.get(club, []):
            score = name_scores(p.name, u.names)
            ranked.append(Candidate(u.id, u.names[0] if u.names else u.id, score.best, stats_agree(p.stats, u.stats),
                                    p.position_code is not None and p.position_code == u.position_code, score.full, score.one_word))
        ranked.sort(key=lambda c: c.name_similarity, reverse=True)
        results.append(_decide(p, ranked))

    claims: dict[str, list[PlayerMatch]] = {}
    for m in results:
        if m.status == "matched" and m.uefa_player_id is not None:
            claims.setdefault(m.uefa_player_id, []).append(m)
    for group in claims.values():
        same_person = len({(m.sport5_team_id, hebrew_skeleton(m.sport5_name)) for m in group}) == 1 and all(
            len(m.sport5_name.split()) > 1 for m in group)
        if len(group) > 1 and same_person:
            for m in group:
                m.reason = "Sport5 lists this player more than once; same portrait for each entry"
        elif len(group) > 1:
            for m in group:
                m.status, m.confidence, m.reason = "ambiguous", None, "UEFA player matched by several Sport5 players"
    return results


# ── Output ─────────────────────────────────────────────────────────────────────────────────────────

ImageStatus = Literal["ok", "missing", "low_res", "error", "unchecked"]
MIN_PORTRAIT_SIDE = 150  # UEFA serves 324x324; a few players only have a 75x75 image


def classify_image(status_code: int | None, width: int | None, height: int | None) -> ImageStatus:
    if status_code is None:
        return "unchecked"
    if status_code == 404:
        return "missing"
    if status_code not in (200, 206):
        return "error"
    if width is not None and height is not None and min(width, height) < MIN_PORTRAIT_SIDE:
        return "low_res"
    return "ok"


def jpeg_size(data: bytes) -> tuple[int, int] | None:
    """(width, height) from a JPEG's start-of-frame marker, if it is within `data`."""
    i = 2
    while i + 9 < len(data) and data[i] == 0xFF:
        marker, length = data[i + 1], int.from_bytes(data[i + 2:i + 4], "big")
        if 0xC0 <= marker <= 0xC3:
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        i += 2 + length
    return None


def mapping_document(results: list[PlayerMatch], sport5_season_id: int, urls: Mapping[str, str],
                     image_status: Mapping[str, ImageStatus], source: Mapping[str, Any], generated_at: datetime) -> dict[str, Any]:
    """The local mapping file: portraits keyed by Sport5 player id, plus the unmatched and ambiguous lists."""
    portraits: dict[str, dict[str, Any]] = {}
    for m in results:
        if m.status != "matched" or m.uefa_player_id is None:
            continue
        portraits[str(m.sport5_player_id)] = {
            "uefa_player_id": m.uefa_player_id,
            "uefa_name": m.uefa_name,
            "url": urls[m.uefa_player_id],
            "image_status": image_status.get(m.uefa_player_id, "unchecked"),
            "confidence": m.confidence,
            "name_similarity": m.name_similarity,
        }

    def row(m: PlayerMatch) -> dict[str, Any]:
        return {"sport5_player_id": m.sport5_player_id, "sport5_name": m.sport5_name, "sport5_team_id": m.sport5_team_id,
                "reason": m.reason, "candidates": [
                    {"uefa_player_id": c.uefa_player_id, "uefa_name": c.uefa_name, "name_similarity": c.name_similarity,
                     "stats_agree": c.stats_agree, "same_position": c.same_position} for c in m.candidates]}

    statuses = [m.status for m in results]
    shown = sum(1 for p in portraits.values() if p["image_status"] in ("ok", "unchecked"))
    return {
        "sport5_season_id": sport5_season_id,
        "generated_at": generated_at.isoformat(),
        "source": dict(source),
        "summary": {"sport5_players": len(results), "matched": statuses.count("matched"),
                    "ambiguous": statuses.count("ambiguous"), "unmatched": statuses.count("unmatched"),
                    "portraits_shown": shown},
        "portraits": portraits,
        "ambiguous": [row(m) for m in results if m.status == "ambiguous"],
        "unmatched": [row(m) for m in results if m.status == "unmatched"],
    }
