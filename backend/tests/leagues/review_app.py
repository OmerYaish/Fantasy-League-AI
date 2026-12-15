"""Loopback-only browser fixture app; never connects to MongoDB or contacts Google.

Run from backend: python -m uvicorn tests.leagues.review_app:app --host 127.0.0.1 --port 8001 --no-access-log
Run the frontend with API_PROXY_TARGET=http://127.0.0.1:8001 on localhost:3001.
All persistence is the rollback-capable transaction double, NOT a real replica set.
"""
from __future__ import annotations

import os
import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Literal
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

import httpx
from authlib.oauth2.rfc7636 import create_s256_code_challenge
from bson import ObjectId
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.api.auth import NO_STORE, CurrentUser, SameOrigin, get_now, get_oidc, get_settings
from app.auth.oidc import JWKS_URI, TOKEN_ENDPOINT, GoogleOIDC
from app.core.canonical import canonical_sha256
from app.core.config import Settings
from app.main import (
    app as production_app, auth_router, fantasy_data_router, health_router, leagues_router,
    points_router, recommendations_router, teams_router,
)
from app.repositories.leagues import LeagueStore
from app.repositories.fantasy import FantasyRepository
from app.repositories.teams import TeamRecord
from app.services.round_entries import squad_for_round
from app.services.squad_window import matchday_schedule
from tests.auth.google_fake import CLIENT_ID, CLIENT_SECRET, claims, make_key, sign
from tests.leagues.db import LeagueDatabase
from tests.teams.data import LEAGUE, SEASON_ID, league_fixtures, league_players, league_rounds, seed, squad, swap
from tests.teams.test_round_entries import lock

ORIGIN = os.environ.get("REVIEW_APP_ORIGIN", "http://localhost:3001")
_origin = urlsplit(ORIGIN)
if (_origin.scheme != "http" or _origin.hostname not in ("localhost", "127.0.0.1")
        or _origin.username or _origin.password or _origin.path or _origin.query or _origin.fragment):
    raise RuntimeError("The synthetic review origin must be a loopback HTTP origin.")
ACCOUNTS = {
    "alice": ("Alice", "אריות הצפון"),
    "bob": ("Bob", "כוכבי הדרום"),
    "carol": ("Carol", "הקבוצה עם השם הארוך במיוחד לחברים"),
    "dave": ("Dave", "חסרים נתונים"),
    "new": ("New manager", None),
    "unnamed": ("Unnamed manager", "קבוצה ללא שם"),
}


class FixtureIdentityProvider(GoogleOIDC):
    def __init__(self):
        self.key = make_key()
        self.codes = {}
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))
        super().__init__(CLIENT_ID, CLIENT_SECRET, f"{ORIGIN}/api/auth/google/callback", self.http)

    def authorization_url(self, state, nonce, code_verifier):
        query = urlsplit(super().authorization_url(state, nonce, code_verifier)).query
        return f"/api/review/google?{query}"

    def handle(self, request):
        if str(request.url) == JWKS_URI:
            return httpx.Response(200, json={"keys": [self.key.as_dict(private=False)]})
        if str(request.url) == TOKEN_ENDPOINT:
            form = parse_qs(request.content.decode())
            attempt = self.codes.pop(form.get("code", [""])[0], None)
            verifier = form.get("code_verifier", [""])[0]
            if attempt is None or create_s256_code_challenge(verifier) != attempt["challenge"]:
                return httpx.Response(400, json={"error": "invalid_grant"})
            account = attempt["account"]
            token = sign(claims(attempt["nonce"], sub=f"review-{account}", name=ACCOUNTS[account][0],
                                email=f"{account}@review.invalid", picture=None), self.key)
            return httpx.Response(200, json={"id_token": token})
        return httpx.Response(404)


def fixture_database():
    db = LeagueDatabase()
    now = datetime.now(UTC)
    shift = timedelta(days=(now.date() - datetime(2026, 10, 2).date()).days)
    rounds = [r.model_copy(update={"is_current": r.id == LEAGUE[2]}) for r in league_rounds()]
    fixtures = [f.model_copy(update={
        "kickoff": f.kickoff + shift, "ended_at": f.ended_at + shift if i < 4 else None,
        "is_finished": i < 4, "status_code": 6 if i < 4 else 1,
    }) for i, f in enumerate(league_fixtures())]
    players = league_players()
    seed(db, fixtures=fixtures, season_rounds=rounds, players=players)
    db.clock = lambda: review_now().replace(tzinfo=None)
    db["seasons"].docs[0]["name"] = "Synthetic browser review season"
    db["seasons"].docs[0]["current_round_id"] = LEAGUE[2]
    db["teams"].docs[:] = [
        {"_id": tid, "id": tid, "season_id": SEASON_ID, "name": f"Review Club {tid}",
         "logo_url": None, "shirt_url": None, "page_url": None}
        for tid in sorted({p.team_id for p in players.values()})
    ]
    teams, users = {}, {}
    for account, (name, team_name) in ACCOUNTS.items():
        uid = ObjectId()
        users[account] = uid
        db["users"].docs.append({"_id": uid, "google_sub": f"review-{account}", "email": f"{account}@review.invalid",
                                 "display_name": name, "avatar_url": None, "created_at": now, "updated_at": now})
        if team_name is None:
            continue
        deadline = (lock(0) + shift).astimezone(UTC).replace(tzinfo=None)
        committed = deadline - timedelta(days=2)
        historical = squad() if account != "carol" else squad(
            starters={"GK": [1], "DEF": [10, 11, 12], "MID": [20, 21, 22, 23, 25], "FWD": [30, 31]},
            bench={"GK": 2, "DEF": 13, "MID": 24, "FWD": 32})
        doc = {"_id": ObjectId(), "user_id": uid, "season_id": SEASON_ID, "name": team_name,
               "squad": historical, "version": 1, "created_at": committed, "updated_at": committed,
               "committed_at": committed, "rounds": {str(LEAGUE[0]): {
                   "squad": historical, "version": 1, "committed_at": committed, "deadline": deadline, "source": "save"}}}
        db["fantasy_teams"].docs.append(doc)
        teams[account] = doc
        if account == "bob":
            # A different, editable next-round lineup must never leak through the historical API.
            editable = swap(squad(captain_id=31), 11, 15)
            next_deadline = (lock(2) + shift).astimezone(UTC).replace(tzinfo=None)
            doc.update(squad=editable, version=2, committed_at=now.replace(tzinfo=None))
            doc["rounds"][str(LEAGUE[2])] = {
                "squad": editable, "version": 2, "committed_at": now.replace(tzinfo=None),
                "deadline": next_deadline, "source": "save"}
    schedule = matchday_schedule(rounds, fixtures, now)[0]
    for account, totals in {"alice": (18, 6), "bob": (12, 12), "carol": (0, -3), "dave": (20, None)}.items():
        doc = teams[account]
        for index, total in enumerate(totals):
            rid = LEAGUE[index]
            entry = squad_for_round(TeamRecord.from_doc(doc), schedule, rid)
            personal = {1: 0, 11: -3, 30: 3, 31: total - 3 if total is not None else None}
            lines = []
            for role, positions in (("starter", entry.squad["starters"]),
                                    ("bench", {p: [pid] for p, pid in entry.squad["bench"].items()})):
                for position, ids in positions.items():
                    for pid in ids:
                        official = personal.get(pid, 0)
                        contribution = None if total is None else 0
                        if total is not None and role == "starter":
                            contribution = official * (2 if pid == 30 else 1)
                        lines.append({"player_id": pid, "position": position, "role": role,
                                      "official_points": official, "contribution": contribution})
            db["matchday_results"].docs.append({
                "user_id": users[account], "team_id": doc["_id"], "season_id": SEASON_ID,
                "round_id": rid, "round_index": index + 1, "status": "incomplete" if total is None else "final",
                "total": total, "revision": 1, "computed_at": now, "players": lines,
                "entry": {"round_id": entry.entry_round_id, "version": entry.team_version,
                          "squad_hash": canonical_sha256(entry.squad), "committed_at": entry.committed_at,
                          "carried_forward": entry.entry_round_id != rid},
            })
    return db, users


@asynccontextmanager
async def lifespan(app):
    app.state.review_now = None
    db, users = fixture_database()
    app.state.db = db
    store = LeagueStore(db)
    league, _ = await store.create(users["alice"], SEASON_ID, "ליגת החברים לבדיקה", "נתונים סינתטיים בלבד", str(uuid4()), datetime.now(UTC))
    for account in ("bob", "carol", "dave"):
        await store.join(users[account], SEASON_ID, league["invite_code"], datetime.now(UTC))
    yield
    await provider.http.aclose()


provider = FixtureIdentityProvider()
app = FastAPI(title="Private leagues synthetic browser fixture",
              exception_handlers=production_app.exception_handlers, lifespan=lifespan)
for router in (health_router, fantasy_data_router, auth_router, leagues_router, teams_router, points_router,
               recommendations_router):
    app.include_router(router, prefix="/api")
config = Settings(_env_file=None, mongodb_uri=None, app_base_url=ORIGIN, google_client_id=CLIENT_ID,
                  google_client_secret=CLIENT_SECRET, session_secret=secrets.token_urlsafe(48),
                  recommendations_warm_up=False)


def review_now():
    return app.state.review_now or datetime.now(UTC)


app.dependency_overrides[get_settings] = lambda: config
app.dependency_overrides[get_oidc] = lambda: provider
app.dependency_overrides[get_now] = review_now


@app.middleware("http")
async def local_only(request: Request, call_next):
    if request.client is None or request.client.host not in ("127.0.0.1", "::1"):
        return HTMLResponse("Loopback fixture only", status_code=403, headers=NO_STORE)
    response = await call_next(request)
    response.headers.update(NO_STORE)
    response.headers["X-Review-Data"] = "synthetic-in-memory"
    return response


@app.get("/api/review/google", response_class=HTMLResponse)
async def fixture_consent(request: Request):
    hidden = "".join(f'<input type="hidden" name="{key}" value="{escape(request.query_params.get(key, ""), quote=True)}">'
                     for key in ("state", "nonce", "code_challenge"))
    buttons = "".join(f'<button name="account" value="{account}" style="display:block;margin:16px;padding:12px">{name}</button>'
                      for account, (name, _) in ACCOUNTS.items())
    return HTMLResponse('<!doctype html><meta charset="utf-8"><title>Synthetic review sign-in</title>'
                        '<h1>Isolated review only — NOT Google</h1><p>Synthetic accounts and in-memory data. No Atlas connection.</p>'
                        f'<form action="/api/review/authorize">{hidden}{buttons}</form>', headers=NO_STORE)


@app.get("/api/review/authorize")
async def fixture_authorize(request: Request, account: str, state: str, nonce: str, code_challenge: str):
    if account not in ACCOUNTS:
        raise HTTPException(400)
    code = secrets.token_urlsafe(32)
    provider.codes[code] = {"account": account, "nonce": nonce, "challenge": code_challenge}
    return RedirectResponse("/api/auth/google/callback?" + urlencode({"state": state, "code": code}), 303, headers=NO_STORE)


@app.post("/api/review/correction")
async def fixture_correction(request: Request, user: CurrentUser, _: SameOrigin, total: int = Body(embed=True)):
    """Simulate a stored-result correction in the in-memory fixture, never run a scoring job."""
    for doc in request.app.state.db["matchday_results"].docs:
        if doc["user_id"] == user.key and doc["round_id"] == LEAGUE[0]:
            doc.update(total=total, revision=doc["revision"] + 1)
            return {"updated": True}
    raise HTTPException(404)


@app.post("/api/review/clock")
async def fixture_clock(request: Request, user: CurrentUser, _: SameOrigin,
                        phase: Literal["before_lock", "at_lock", "after_lock", "before_kickoff",
                                       "during_matches", "after_matches", "reset"] = Body(embed=True)):
    """Control only this isolated app's clock and synthetic fixture status, never the system clock."""
    db = request.app.state.db
    schedule = matchday_schedule(league_rounds(), await FantasyRepository(db).fixtures(SEASON_ID), review_now())[0]
    target = next(m for m in schedule if m.round_id == LEAGUE[2])
    times = {
        "before_lock": target.locks_at - timedelta(seconds=1),
        "at_lock": target.locks_at,
        "after_lock": target.locks_at + timedelta(seconds=1),
        "before_kickoff": target.first_kickoff - timedelta(seconds=1),
        "during_matches": target.first_kickoff + timedelta(minutes=1),
        "after_matches": target.first_kickoff + timedelta(days=1),
        "reset": None,
    }
    app.state.review_now = times[phase]
    for fixture in db["fixtures"].docs:
        if fixture["round_id"] == LEAGUE[2]:
            finished = phase == "after_matches"
            fixture.update(is_finished=finished, status_code=6 if finished else 1,
                           ended_at=fixture["kickoff"] + timedelta(minutes=115) if finished else None)
    return {"server_time": review_now().isoformat(), "deadline": target.locks_at.isoformat(),
            "first_kickoff": target.first_kickoff.isoformat()}
