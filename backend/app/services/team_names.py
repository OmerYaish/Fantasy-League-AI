"""Validation shared by first-save and one-time legacy team naming."""
import unicodedata

DEFAULT_TEAM_NAME = "קבוצה ללא שם"
MAX_TEAM_NAME = 30


class InvalidTeamName(ValueError):
    pass


def saved_team_name(value: str | None) -> str | None:
    name = (value or "").strip()
    return name if name and name != DEFAULT_TEAM_NAME else None


def validate_team_name(value: str | None) -> str:
    if value is not None and any(unicodedata.category(char) in {"Cc", "Cf"} for char in value):
        raise InvalidTeamName("שם הקבוצה אינו יכול להכיל תווי בקרה.")
    name = saved_team_name(value)
    if name is None:
        raise InvalidTeamName("יש לבחור שם לקבוצה לפני השמירה.")
    if len(name) > MAX_TEAM_NAME:
        raise InvalidTeamName("שם הקבוצה יכול להכיל עד 30 תווים.")
    return name
