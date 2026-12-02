"""Build the local UEFA-portrait mapping for the current Sport5 season (local use only; see README).

Reads UEFA Fantasy's public feeds (web config, fixtures, players) and Sport5's public player pool, matches
players club by club, optionally checks each matched portrait URL, and writes one JSON file under the
git-ignored `backend/data/`. No image is downloaded or stored: the file holds UEFA's own image URLs.
"""
from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.ingestion.uefa import UefaSnapshot, match_teams
from app.ingestion.uefa_portraits import (
    ImageStatus,
    SeasonLine,
    Sport5Player,
    classify_image,
    current_matchday,
    jpeg_size,
    mapping_document,
    match_players,
    parse_uefa_players,
    portrait_url,
)
from app.models.fantasy import Player, Team

UEFA_FEEDS = "https://gaming.uefa.com/en/uclfantasy/services/feeds"
UEFA_TOUR_ID = 90  # UCL Fantasy 2026/27; UEFA's config carries it as `tourId`
REQUEST_GAP_SECONDS = 0.5  # spacing between portrait checks


def mapping_path(directory: Path, sport5_season_id: int) -> Path:
    return directory / f"season_{sport5_season_id}.json"


def sport5_players(players: list[Player]) -> list[Sport5Player]:
    def count(p: Player, key: str) -> int | None:
        comp = (p.official_stats or {}).get(key)
        return comp.count if comp is not None else None

    return [
        Sport5Player(
            id=p.id, team_id=p.team_id, name=p.name or "", position_code=p.position_code,
            stats=SeasonLine(count(p, "MinutesPlayed"), count(p, "Goals"), count(p, "Assists"),
                             count(p, "YellowCards"), count(p, "RedCards")),
        )
        for p in players if p.name
    ]


@dataclass
class UefaSource:
    """UEFA's public game feeds, fetched once each."""

    http: httpx.Client

    def json(self, url: str) -> Any:
        resp = self.http.get(url)
        resp.raise_for_status()
        return resp.json()

    def config(self) -> dict[str, Any]:
        return self.json(f"{UEFA_FEEDS}/config/web.json")

    def matchday(self) -> int:
        return current_matchday(self.json(f"{UEFA_FEEDS}/fixtures/fixtures_{UEFA_TOUR_ID}_en.json"))

    def players(self, matchday: int) -> tuple[str, dict[str, Any]]:
        url = f"{UEFA_FEEDS}/players/players_{UEFA_TOUR_ID}_en_{matchday}.json"
        return url, self.json(url)


def find_config_value(config: Any, key: str) -> Any:
    """First value stored under `key` anywhere in UEFA's nested web config."""
    if isinstance(config, dict):
        if key in config:
            return config[key]
        values = config.values()
    elif isinstance(config, list):
        values = config
    else:
        return None
    for value in values:
        found = find_config_value(value, key)
        if found is not None:
            return found
    return None


def check_images(http: httpx.Client, urls: dict[str, str], sleep: Callable[[float], None] = time.sleep,
                 progress: Callable[[int, int], None] | None = None) -> dict[str, ImageStatus]:
    """A small ranged GET per portrait (status and JPEG size only; nothing is kept), spaced out.

    The size marker usually sits in the first 4 KB; photos with large metadata get one wider read.
    """
    result: dict[str, ImageStatus] = {}
    for n, (uefa_id, url) in enumerate(urls.items(), 1):
        try:
            resp = http.get(url, headers={"Range": "bytes=0-4095"})
            size = jpeg_size(resp.content) if resp.status_code in (200, 206) else None
            if size is None and resp.status_code == 206:
                sleep(REQUEST_GAP_SECONDS)
                resp = http.get(url, headers={"Range": "bytes=0-65535"})
                size = jpeg_size(resp.content) if resp.status_code in (200, 206) else None
            result[uefa_id] = classify_image(resp.status_code, *(size or (None, None)))
        except httpx.HTTPError:
            result[uefa_id] = "error"
        if progress:
            progress(n, len(urls))
        sleep(REQUEST_GAP_SECONDS)
    return result


@dataclass
class PortraitSyncSummary:
    document: dict[str, Any]
    path: Path | None

    def format(self) -> str:
        s = self.document["summary"]
        statuses: dict[str, int] = {}
        for p in self.document["portraits"].values():
            statuses[p["image_status"]] = statuses.get(p["image_status"], 0) + 1
        lines = [
            f"Sport5 season {self.document['sport5_season_id']}: {s['sport5_players']} players",
            f"  matched {s['matched']}  ambiguous {s['ambiguous']}  unmatched {s['unmatched']}",
            f"  matched portrait images: {', '.join(f'{k} {v}' for k, v in sorted(statuses.items())) or 'none'}",
            f"  portraits shown: {s['portraits_shown']}",
        ]
        lines.append(f"  written to {self.path}" if self.path else "  dry run: nothing written")
        return "\n".join(lines)


def build_portrait_mapping(players: list[Player], teams: list[Team], snapshot: UefaSnapshot, sport5_season_id: int,
                           uefa: UefaSource, check: bool, progress: Callable[[int, int], None] | None = None) -> dict[str, Any]:
    club_of_team = {m.sport5_team_id: m.club.uefa_club_id for m in match_teams({t.id: t.name for t in teams}, snapshot)
                    if m.status == "matched" and m.club is not None}
    config = uefa.config()
    template = find_config_value(config, "END_POINT_PLAYER_IMAGE")
    version = find_config_value(config, "imgVersion")
    if not template:
        raise ValueError("UEFA web config has no END_POINT_PLAYER_IMAGE")
    matchday = uefa.matchday()
    feed_url, feed = uefa.players(matchday)
    results = match_players(sport5_players(players), parse_uefa_players(feed), club_of_team)
    urls = {m.uefa_player_id: portrait_url(template, m.uefa_player_id, version)
            for m in results if m.status == "matched" and m.uefa_player_id}
    statuses = check_images(uefa.http, urls, progress=progress) if check else {}
    source = {"uefa_players_feed": feed_url, "uefa_matchday": matchday, "image_template": template, "image_version": version,
              "clubs_mapped": len(club_of_team), "images_checked": check}
    return mapping_document(results, sport5_season_id, urls, statuses, source, datetime.now(UTC))


def write_mapping(document: dict[str, Any], directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = mapping_path(directory, document["sport5_season_id"])
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    return path
