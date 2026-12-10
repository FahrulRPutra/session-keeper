from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

CREDENTIAL_TYPES = ("cookie", "local_storage", "session_storage", "request_header")
DEFAULT_LOGIN_URL_PATTERNS = ("accounts.google.com", "/login")
DEFAULT_REFRESH_INTERVAL_SECONDS = 300
DEFAULT_SETTLE_SECONDS = 5
DEFAULT_LOGIN_RECHECK_SECONDS = 30
DEFAULT_LOGIN_PAUSE_SECONDS = 300
DEFAULT_CONFIG_WATCH_SECONDS = 5
DEFAULT_ALLOWED_HOSTS = ("localhost", "127.0.0.1", "::1")
ANY_HOST = "*"


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Check:
    url: str
    expect_status: int = 200


@dataclass(frozen=True)
class Credential:
    type: str
    names: tuple[str, ...] = ()
    key: Optional[str] = None
    header: Optional[str] = None
    url_pattern: Optional[str] = None
    header_template: Optional[str] = None


@dataclass(frozen=True)
class Site:
    name: str
    url: str
    credential: Credential
    check: Optional[Check] = None
    login_url_patterns: tuple[str, ...] = DEFAULT_LOGIN_URL_PATTERNS


@dataclass(frozen=True)
class Config:
    sites: tuple[Site, ...]
    refresh_interval_seconds: int = DEFAULT_REFRESH_INTERVAL_SECONDS
    settle_seconds: int = DEFAULT_SETTLE_SECONDS
    profile_dir: str = "/data/profile"
    session_cookies_file: str = "/data/session-cookies.json"
    login_recheck_seconds: int = DEFAULT_LOGIN_RECHECK_SECONDS
    login_pause_seconds: int = DEFAULT_LOGIN_PAUSE_SECONDS
    config_watch_seconds: int = DEFAULT_CONFIG_WATCH_SECONDS
    allowed_hosts: tuple[str, ...] = DEFAULT_ALLOWED_HOSTS

    def site(self, name: str) -> Site:
        for site in self.sites:
            if site.name == name:
                return site
        raise ConfigError(f"unknown site: {name}")


def load_config(path: str | Path) -> Config:
    raw = yaml.safe_load(Path(path).read_text()) or {}
    return parse_config(raw)


def parse_config(raw: dict) -> Config:
    sites_raw = raw.get("sites") or []
    if not sites_raw:
        raise ConfigError("config needs at least one site")

    sites = tuple(_parse_site(item) for item in sites_raw)
    names = [site.name for site in sites]
    if len(names) != len(set(names)):
        raise ConfigError("site names must be unique")

    return Config(
        sites=sites,
        refresh_interval_seconds=int(raw.get("refresh_interval_seconds", DEFAULT_REFRESH_INTERVAL_SECONDS)),
        settle_seconds=int(raw.get("settle_seconds", DEFAULT_SETTLE_SECONDS)),
        profile_dir=str(raw.get("profile_dir", "/data/profile")),
        session_cookies_file=str(raw.get("session_cookies_file", "/data/session-cookies.json")),
        login_recheck_seconds=_parse_off_or_seconds(raw, "login_recheck_seconds", DEFAULT_LOGIN_RECHECK_SECONDS),
        login_pause_seconds=_parse_off_or_seconds(raw, "login_pause_seconds", DEFAULT_LOGIN_PAUSE_SECONDS),
        config_watch_seconds=_parse_off_or_seconds(raw, "config_watch_seconds", DEFAULT_CONFIG_WATCH_SECONDS),
        allowed_hosts=_parse_allowed_hosts(raw),
    )


def _parse_allowed_hosts(raw: dict) -> tuple[str, ...]:
    hosts = raw.get("allowed_hosts", list(DEFAULT_ALLOWED_HOSTS))
    if not isinstance(hosts, list) or not hosts or not all(isinstance(host, str) and host for host in hosts):
        raise ConfigError(f"allowed_hosts must be a non-empty list of host names, or [\"{ANY_HOST}\"] to allow any")
    return tuple(host.lower() for host in hosts)


def _parse_off_or_seconds(raw: dict, key: str, default: int) -> int:
    seconds = int(raw.get(key, default))
    if seconds < 0:
        raise ConfigError(f"{key} must be 0 (off) or more")
    return seconds


def _parse_site(item: dict) -> Site:
    name = item.get("name")
    url = item.get("url")
    if not name or not url:
        raise ConfigError("every site needs a name and a url")

    check_raw = item.get("check")
    check = Check(url=check_raw["url"], expect_status=int(check_raw.get("expect_status", 200))) if check_raw else None

    return Site(
        name=name,
        url=url,
        credential=_parse_credential(name, item.get("credential") or {}),
        check=check,
        login_url_patterns=tuple(item.get("login_url_patterns", DEFAULT_LOGIN_URL_PATTERNS)),
    )


def _parse_credential(site_name: str, raw: dict) -> Credential:
    credential_type = raw.get("type", "cookie")
    if credential_type not in CREDENTIAL_TYPES:
        raise ConfigError(f"{site_name}: credential type must be one of {', '.join(CREDENTIAL_TYPES)}")

    credential = Credential(
        type=credential_type,
        names=tuple(raw.get("names", ())),
        key=raw.get("key"),
        header=raw.get("header"),
        url_pattern=raw.get("url_pattern"),
        header_template=raw.get("header_template"),
    )

    needs_key = credential_type in ("local_storage", "session_storage")
    if needs_key and not credential.key:
        raise ConfigError(f"{site_name}: {credential_type} credential needs a key")
    if credential_type == "request_header" and not credential.header:
        raise ConfigError(f"{site_name}: request_header credential needs a header")
    return credential

