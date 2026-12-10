import pytest

from session_keeper.config import parse_config
from session_keeper.extract import STATUS_LOGIN_NEEDED, STATUS_OK
from session_keeper.keeper import SiteState, seconds_until_next_check, sites_awaiting_login


@pytest.mark.parametrize("until_full, recheck, waiting, expected", [
    (300, 30, True, 30),
    (300, 30, False, 300),
    (10, 30, True, 10),
    (300, 0, True, 300),
    (-5, 30, True, 0),
    (-5, 30, False, 0),
])
def test_seconds_until_next_check(until_full, recheck, waiting, expected):
    assert seconds_until_next_check(until_full, recheck, waiting) == expected


def test_sites_awaiting_login_keeps_only_checked_sites_that_need_login():
    config = parse_config({"sites": [
        {"name": "checked", "url": "https://a.example/", "check": {"url": "https://a.example/api"}},
        {"name": "unchecked", "url": "https://b.example/"},
        {"name": "healthy", "url": "https://c.example/", "check": {"url": "https://c.example/api"}},
    ]})
    states = {
        "checked": SiteState(site="checked", status=STATUS_LOGIN_NEEDED),
        "unchecked": SiteState(site="unchecked", status=STATUS_LOGIN_NEEDED),
        "healthy": SiteState(site="healthy", status=STATUS_OK),
    }

    assert [site.name for site in sites_awaiting_login(config.sites, states)] == ["checked"]
