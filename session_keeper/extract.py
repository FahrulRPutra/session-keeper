from __future__ import annotations

from typing import Iterable, Optional

from session_keeper.config import Credential

STATUS_OK = "ok"
STATUS_LOGIN_NEEDED = "login_needed"
STATUS_ERROR = "error"
STATUS_PENDING = "pending"


def cookie_header(cookies: Iterable[dict], names: tuple[str, ...] = ()) -> str:
    selected = [cookie for cookie in cookies if not names or cookie["name"] in names]
    return "; ".join(f"{cookie['name']}={cookie['value']}" for cookie in selected)


def ready_header(credential: Credential, value: str) -> Optional[str]:
    if credential.type == "cookie":
        return f"Cookie: {value}"
    if credential.type == "request_header":
        return f"{credential.header}: {value}"
    if credential.header_template:
        return credential.header_template.format(value=value)
    return None


def is_login_url(url: str, patterns: tuple[str, ...]) -> bool:
    return any(pattern in url for pattern in patterns)


def resolve_status(final_url: str, login_patterns: tuple[str, ...], check_status: Optional[int],
                   expected_status: int, value: str) -> str:
    if is_login_url(final_url, login_patterns):
        return STATUS_LOGIN_NEEDED
    if check_status is not None and check_status != expected_status:
        return STATUS_LOGIN_NEEDED
    if not value:
        return STATUS_LOGIN_NEEDED
    return STATUS_OK
