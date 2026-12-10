import pytest

from session_keeper.config import ConfigError, parse_config


def site(**overrides):
    base = {"name": "grafana", "url": "https://grafana.example.com/", "credential": {"type": "cookie"}}
    base.update(overrides)
    return base


def test_parse_config_reads_sites_and_defaults():
    config = parse_config({"sites": [site(check={"url": "https://grafana.example.com/api/user"})]})

    assert config.refresh_interval_seconds == 300
    assert config.settle_seconds == 5
    assert config.profile_dir == "/data/profile"
    assert config.session_cookies_file == "/data/session-cookies.json"
    assert config.login_recheck_seconds == 30
    assert config.login_pause_seconds == 300
    assert config.config_watch_seconds == 5
    assert config.allowed_hosts == ("localhost", "127.0.0.1", "::1")
    grafana = config.site("grafana")
    assert grafana.url == "https://grafana.example.com/"
    assert grafana.credential.type == "cookie"
    assert grafana.credential.names == ()
    assert grafana.check.url == "https://grafana.example.com/api/user"
    assert grafana.check.expect_status == 200
    assert grafana.login_url_patterns == ("accounts.google.com", "/login")


def test_parse_config_defaults_credential_to_cookie():
    config = parse_config({"sites": [{"name": "a", "url": "https://a.example/"}]})

    assert config.site("a").credential.type == "cookie"


def test_parse_config_reads_overrides():
    config = parse_config({
        "refresh_interval_seconds": 60,
        "settle_seconds": 2,
        "profile_dir": "/tmp/p",
        "session_cookies_file": "/tmp/s.json",
        "login_recheck_seconds": 0,
        "login_pause_seconds": 60,
        "config_watch_seconds": 0,
        "allowed_hosts": ["LocalHost", "session-keeper"],
        "sites": [site(login_url_patterns=["/sso"], credential={"type": "cookie", "names": ["grafana_session"]})],
    })

    assert config.refresh_interval_seconds == 60
    assert config.settle_seconds == 2
    assert config.profile_dir == "/tmp/p"
    assert config.session_cookies_file == "/tmp/s.json"
    assert config.login_recheck_seconds == 0
    assert config.login_pause_seconds == 60
    assert config.config_watch_seconds == 0
    assert config.allowed_hosts == ("localhost", "session-keeper")
    assert config.site("grafana").login_url_patterns == ("/sso",)
    assert config.site("grafana").credential.names == ("grafana_session",)


@pytest.mark.parametrize("raw, message", [
    ({}, "at least one site"),
    ({"sites": [{"name": "a"}]}, "name and a url"),
    ({"sites": [site(), site()]}, "unique"),
    ({"sites": [site(credential={"type": "password"})]}, "credential type"),
    ({"sites": [site(credential={"type": "local_storage"})]}, "needs a key"),
    ({"sites": [site(credential={"type": "session_storage"})]}, "needs a key"),
    ({"sites": [site(credential={"type": "request_header"})]}, "needs a header"),
    ({"login_recheck_seconds": -1, "sites": [site()]}, "login_recheck_seconds"),
    ({"login_pause_seconds": -1, "sites": [site()]}, "login_pause_seconds"),
    ({"config_watch_seconds": -1, "sites": [site()]}, "config_watch_seconds"),
    ({"allowed_hosts": [], "sites": [site()]}, "allowed_hosts"),
    ({"allowed_hosts": "localhost", "sites": [site()]}, "allowed_hosts"),
    ({"allowed_hosts": [""], "sites": [site()]}, "allowed_hosts"),
])
def test_parse_config_rejects_invalid(raw, message):
    with pytest.raises(ConfigError, match=message):
        parse_config(raw)


def test_site_lookup_rejects_unknown_name():
    config = parse_config({"sites": [site()]})

    with pytest.raises(ConfigError, match="unknown site: nope"):
        config.site("nope")
