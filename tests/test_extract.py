import pytest

from session_keeper.config import Credential
from session_keeper.extract import (
    STATUS_LOGIN_NEEDED,
    STATUS_OK,
    cookie_header,
    host_without_port,
    is_allowed_host,
    is_login_url,
    ready_header,
    resolve_status,
)

COOKIES = [{"name": "a", "value": "1"}, {"name": "b", "value": "2"}]
LOGIN_PATTERNS = ("accounts.google.com", "/login")


def test_cookie_header_joins_all_cookies():
    assert cookie_header(COOKIES) == "a=1; b=2"


def test_cookie_header_keeps_only_named_cookies():
    assert cookie_header(COOKIES, ("b",)) == "b=2"


def test_cookie_header_is_empty_without_cookies():
    assert cookie_header([]) == ""


@pytest.mark.parametrize("credential, expected", [
    (Credential(type="cookie"), "Cookie: a=1"),
    (Credential(type="request_header", header="Authorization"), "Authorization: a=1"),
    (Credential(type="local_storage", key="t", header_template="Authorization: Bearer {value}"),
     "Authorization: Bearer a=1"),
    (Credential(type="session_storage", key="t"), None),
])
def test_ready_header(credential, expected):
    assert ready_header(credential, "a=1") == expected


@pytest.mark.parametrize("url, expected", [
    ("https://accounts.google.com/o/oauth2", True),
    ("https://grafana.example.com/login?redirect=%2F", True),
    ("https://grafana.example.com/d/abc", False),
])
def test_is_login_url(url, expected):
    assert is_login_url(url, LOGIN_PATTERNS) is expected


@pytest.mark.parametrize("final_url, check_status, value, expected", [
    ("https://grafana.example.com/", 200, "a=1", STATUS_OK),
    ("https://grafana.example.com/", None, "a=1", STATUS_OK),
    ("https://accounts.google.com/signin", 200, "a=1", STATUS_LOGIN_NEEDED),
    ("https://grafana.example.com/", 401, "a=1", STATUS_LOGIN_NEEDED),
    ("https://grafana.example.com/", 302, "a=1", STATUS_LOGIN_NEEDED),
    ("https://grafana.example.com/", 200, "", STATUS_LOGIN_NEEDED),
])
def test_resolve_status(final_url, check_status, value, expected):
    assert resolve_status(final_url, LOGIN_PATTERNS, check_status, 200, value) == expected


@pytest.mark.parametrize("host_header, expected", [
    ("localhost:8787", "localhost"),
    ("LOCALHOST", "localhost"),
    ("127.0.0.1:8787", "127.0.0.1"),
    ("[::1]:8787", "::1"),
    ("[::1]", "::1"),
    ("::1", "::1"),
])
def test_host_without_port(host_header, expected):
    assert host_without_port(host_header) == expected


@pytest.mark.parametrize("host_header, allowed, expected", [
    ("localhost:8787", ("localhost", "127.0.0.1"), True),
    ("127.0.0.1:8787", ("localhost", "127.0.0.1"), True),
    ("evil.example.com:8787", ("localhost", "127.0.0.1"), False),
    ("localhost.evil.example.com", ("localhost",), False),
    ("", ("localhost",), False),
    ("evil.example.com", ("*",), True),
    ("session-keeper:8787", ("localhost", "session-keeper"), True),
])
def test_is_allowed_host(host_header, allowed, expected):
    assert is_allowed_host(host_header, allowed) is expected
