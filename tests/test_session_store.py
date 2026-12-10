import json
import stat

from session_keeper.session_store import load_session_cookies, save_session_cookies, select_session_cookies

SESSION_COOKIE = {
    "name": "sso", "value": "s1", "domain": ".example.com", "path": "/", "expires": -1,
    "httpOnly": True, "secure": True, "sameSite": "Lax",
}
PERSISTENT_COOKIE = {
    "name": "grafana_session", "value": "p1", "domain": "grafana.example.com", "path": "/", "expires": 1900000000,
    "httpOnly": True, "secure": True, "sameSite": "Lax",
}


def test_select_session_cookies_keeps_only_cookies_without_expiry():
    selected = select_session_cookies([SESSION_COOKIE, PERSISTENT_COOKIE])

    assert selected == [{
        "name": "sso", "value": "s1", "domain": ".example.com", "path": "/",
        "httpOnly": True, "secure": True, "sameSite": "Lax",
    }]


def test_select_session_cookies_drops_unknown_fields():
    selected = select_session_cookies([{**SESSION_COOKIE, "partitionKey": "x"}])

    assert "partitionKey" not in selected[0]
    assert "expires" not in selected[0]


def test_save_then_load_round_trips_session_cookies(tmp_path):
    path = tmp_path / "session-cookies.json"

    save_session_cookies(path, [SESSION_COOKIE, PERSISTENT_COOKIE])

    loaded = load_session_cookies(path)
    assert [cookie["name"] for cookie in loaded] == ["sso"]
    assert loaded[0]["value"] == "s1"
    assert not (tmp_path / "session-cookies.json.tmp").exists()


def test_save_session_cookies_is_private_to_owner(tmp_path):
    path = tmp_path / "session-cookies.json"

    save_session_cookies(path, [SESSION_COOKIE])

    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_save_session_cookies_replaces_previous_content(tmp_path):
    path = tmp_path / "session-cookies.json"
    save_session_cookies(path, [SESSION_COOKIE])

    save_session_cookies(path, [PERSISTENT_COOKIE])

    assert load_session_cookies(path) == []


def test_load_session_cookies_returns_empty_when_file_missing(tmp_path):
    assert load_session_cookies(tmp_path / "missing.json") == []


def test_load_session_cookies_returns_empty_when_file_corrupt(tmp_path):
    path = tmp_path / "session-cookies.json"
    path.write_text("{not json")

    assert load_session_cookies(path) == []


def test_load_session_cookies_returns_empty_when_not_a_list(tmp_path):
    path = tmp_path / "session-cookies.json"
    path.write_text(json.dumps({"name": "sso"}))

    assert load_session_cookies(path) == []
