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

    # Local-only UEFA portraits (python -m app.cli sync-portraits); served only when the mapping file exists.
    uefa_portraits_enabled: bool = True
    uefa_portraits_dir: Path = Path(__file__).resolve().parents[2] / "data" / "uefa" / "player_portraits"


settings = Settings()
