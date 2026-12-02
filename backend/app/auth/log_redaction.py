"""Keeps sign-in secrets out of access logs.

Google redirects to the callback with the one-time authorization code and the state in the query string,
and uvicorn's access log records the full path. This filter drops the query string of every auth-route
line, so no code, state or error detail from Google is written to logs.
"""
from __future__ import annotations

import logging

from app.auth.config import LOGIN_BINDING_PATH

REDACTED = "?[redacted]"


class RedactAuthQueryFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        # uvicorn.access logs with args (client_addr, method, full_path, http_version, status_code)
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            path, sep, _ = args[2].partition("?")
            if sep and path.startswith(LOGIN_BINDING_PATH):
                record.args = (*args[:2], path + REDACTED, *args[3:])
        return True


def install_access_log_redaction(logger_name: str = "uvicorn.access") -> None:
    logger = logging.getLogger(logger_name)
    if not any(isinstance(f, RedactAuthQueryFilter) for f in logger.filters):
        logger.addFilter(RedactAuthQueryFilter())
