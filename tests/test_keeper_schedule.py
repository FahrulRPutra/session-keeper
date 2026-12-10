import pytest

from session_keeper.config import parse_config
from session_keeper.extract import STATUS_LOGIN_NEEDED, STATUS_OK, STATUS_PENDING
from session_keeper.keeper import (
    SiteState,
    fields_needing_restart,
    merge_states,
    seconds_until_next_check,
    should_pause_refreshes,
    sites_awaiting_login,
)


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


def test_sites_awaiting_login_includes_unchecked_sites_with_an_open_login_tab():
    config = parse_config({"sites": [
        {"name": "unchecked", "url": "https://b.example/"},
        {"name": "other", "url": "https://d.example/"},
    ]})
    states = {
        "unchecked": SiteState(site="unchecked", status=STATUS_LOGIN_NEEDED),
        "other": SiteState(site="other", status=STATUS_LOGIN_NEEDED),
    }

    assert [site.name for site in sites_awaiting_login(config.sites, states, {"unchecked"})] == ["unchecked"]


@pytest.mark.parametrize("ages, pause, expected", [
    ([], 300, False),
    ([10.0], 300, True),
    ([400.0], 300, False),
    ([400.0, 20.0], 300, True),
    ([10.0], 0, False),
])
def test_should_pause_refreshes(ages, pause, expected):
    assert should_pause_refreshes(ages, pause) is expected


def test_fields_needing_restart_lists_only_changed_restart_fields():
    old = parse_config({"sites": [{"name": "a", "url": "https://a.example/"}]})
    new = parse_config({
        "profile_dir": "/other", "refresh_interval_seconds": 60, "sites": [{"name": "a", "url": "https://a.example/"}],
    })

    assert fields_needing_restart(old, new) == ["profile_dir"]
    assert fields_needing_restart(old, old) == []


def test_merge_states_keeps_unchanged_resets_changed_adds_new_and_drops_removed():
    old = parse_config({"sites": [
        {"name": "same", "url": "https://a.example/"},
        {"name": "moved", "url": "https://b.example/"},
        {"name": "gone", "url": "https://c.example/"},
    ]})
    new = parse_config({"sites": [
        {"name": "same", "url": "https://a.example/"},
        {"name": "moved", "url": "https://b2.example/"},
        {"name": "added", "url": "https://d.example/"},
    ]})
    states = {name: SiteState(site=name, status=STATUS_OK, value="v") for name in ("same", "moved", "gone")}

    merged, changed = merge_states(states, old.sites, new.sites)

    assert list(merged) == ["same", "moved", "added"]
    assert merged["same"] is states["same"]
    assert merged["moved"].status == STATUS_PENDING
    assert merged["added"].status == STATUS_PENDING
    assert changed == ["moved", "added"]
