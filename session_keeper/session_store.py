from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger("session_keeper")

SESSION_COOKIE_EXPIRES = -1
RESTORABLE_FIELDS = ("name", "value", "domain", "path", "httpOnly", "secure", "sameSite")
FILE_MODE = 0o600


def select_session_cookies(cookies: list[dict]) -> list[dict]:
    return [
        {field: cookie[field] for field in RESTORABLE_FIELDS if field in cookie}
        for cookie in cookies
        if cookie.get("expires", SESSION_COOKIE_EXPIRES) == SESSION_COOKIE_EXPIRES
    ]


def save_session_cookies(path: str | Path, cookies: list[dict]) -> None:
    target = Path(path)
    temporary = target.with_name(target.name + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
    with os.fdopen(fd, "w") as file:
        json.dump(select_session_cookies(cookies), file)
    os.replace(temporary, target)


def load_session_cookies(path: str | Path) -> list[dict]:
    target = Path(path)
    if not target.exists():
        return []
    try:
        cookies = json.loads(target.read_text())
    except (OSError, ValueError) as exc:
        log.warning("ignoring unreadable session cookie file: %s", type(exc).__name__)
        return []
    return cookies if isinstance(cookies, list) else []
