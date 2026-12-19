"""Application settings, read from environment variables or `backend/.env`."""
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Fantasy League Optimizer API"
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    sport5_api_base_url: str = "https://dreamteam.sport5.co.il/api"
    sport5_timeout_seconds: float = 30.0
    sport5_league_id: int = 5  # Sport5 "Fantasy League" (UEFA Champions League)
    sport5_season_id: int | None = None  # override; by default the league's currentSeasonId is used

    mongodb_uri: SecretStr | None = None  # e.g. an Atlas mongodb+srv:// connection string; never commit it
    mongodb_database: str = "fantasy_league"
    mongodb_timeout_ms: int = 5000
    # Build the upcoming matchday's recommendation predictions in the background at startup (read-only).
    # Default: on, except on Vercel, where an instance may be frozen after each response and every cold start
    # would spend CPU on a build no request asked for; there the first request builds (and caches) instead.
    recommendations_warm_up: bool | None = None
    # Share built recommendation predictions between server instances through MongoDB (collection
    # recommendation_prediction_cache; see app/services/recommendation_predictions.py). Off unless set: turning it on
    # lets the API write that collection.
    recommendations_shared_cache: bool = False

    # Google sign-in (OpenID Connect). The client secret and session secret stay server-side; sign-in is
    # refused until all three of google_client_id, google_client_secret and session_secret are set.
    app_base_url: str = "http://localhost:3000"  # the origin users browse; redirects and cookies belong to it
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str | None = None  # default: {app_base_url}/api/auth/google/callback
    session_secret: SecretStr | None = None  # at least 32 characters; keys the stored session-token hashes
    session_ttl_days: int = 30
    cookie_secure: bool | None = None  # default: true when app_base_url is https

    # UEFA portraits (python -m app.cli sync-portraits); served only when the mapping file exists. On by default,
    # including on Vercel (the mapping file is part of the bundle); set false to show Sport5 photos only.
    uefa_portraits_enabled: bool = True
    uefa_portraits_dir: Path = Path(__file__).resolve().parents[2] / "data" / "uefa" / "player_portraits"

    # Shared, MongoDB-backed request limits for abuse-prone endpoints (see app/api/rate_limit.py).
    # Default: on when running on Vercel, off locally.
    rate_limits_enabled: bool | None = None

    # Set to "1" by Vercel in builds and functions; never set it locally.
    vercel: str | None = None
    # Set by Vercel: "production", "preview" or "development".
    vercel_env: str | None = None

    @property
    def on_vercel(self) -> bool:
        return self.vercel == "1"

    @property
    def database_allowed(self) -> bool:
        """Only Vercel's Production environment may open the database. A Preview deployment (any pushed branch)
        runs unreviewed code, so it gets no client even if a connection string reaches it by mistake."""
        return not self.on_vercel or self.vercel_env == "production"

    @property
    def portraits_enabled(self) -> bool:
        return self.uefa_portraits_enabled

    @property
    def warm_up_recommendations(self) -> bool:
        return self.recommendations_warm_up if self.recommendations_warm_up is not None else not self.on_vercel


settings = Settings()
