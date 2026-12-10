from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlsplit

from playwright.async_api import BrowserContext, Page, Playwright, async_playwright

from session_keeper.config import Config, Site
from session_keeper.extract import (
    STATUS_ERROR,
    STATUS_LOGIN_NEEDED,
    STATUS_OK,
    STATUS_PENDING,
    cookie_header,
    is_login_url,
    ready_header,
    resolve_status,
)
from session_keeper.session_store import load_session_cookies, save_session_cookies

log = logging.getLogger("session_keeper")

# Google refuses to sign in to a browser that announces automation.
CHROMIUM_ARGS = ["--disable-blink-features=AutomationControlled", "--start-maximized"]
IGNORED_DEFAULT_ARGS = ["--enable-automation"]
NAVIGATION_TIMEOUT_MS = 60_000
RESTART_ONLY_FIELDS = ("profile_dir", "session_cookies_file")


@dataclass
class SiteState:
    site: str
    status: str = STATUS_PENDING
    value: str = ""
    header: Optional[str] = None
    refreshed_at: Optional[str] = None
    final_url: Optional[str] = None
    error: Optional[str] = None

    def public(self, include_value: bool) -> dict:
        data = asdict(self)
        if not include_value:
            data.pop("value")
            data.pop("header")
        elif self.status != STATUS_OK:
            data["value"] = ""
            data["header"] = None
        return data


@dataclass
class LoginTab:
    page: Page
    opened_at: float


class SessionKeeper:
    def __init__(self, config: Config):
        self.config = config
        self.states = {site.name: SiteState(site=site.name) for site in config.sites}
        self._playwright: Optional[Playwright] = None
        self._context: Optional[BrowserContext] = None
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()
        self._login_tabs: dict[str, LoginTab] = {}

    async def start(self) -> None:
        self._playwright = await async_playwright().start()
        self._context = await self._playwright.chromium.launch_persistent_context(
            user_data_dir=self.config.profile_dir,
            headless=False,
            no_viewport=True,
            args=CHROMIUM_ARGS,
            ignore_default_args=IGNORED_DEFAULT_ARGS,
        )
        await self._restore_session_cookies()

    async def _restore_session_cookies(self) -> None:
        cookies = load_session_cookies(self.config.session_cookies_file)
        if not cookies:
            return
        try:
            await self._context.add_cookies(cookies)
        except Exception as exc:  # a stale or malformed cookie must not stop startup
            log.warning("could not restore session cookies: %s", type(exc).__name__)
            return
        log.info("restored session cookies count=%d", len(cookies))

    async def _persist_session_cookies(self) -> None:
        # Chromium drops cookies without an expiry when it exits, so they are kept outside the profile.
        try:
            save_session_cookies(self.config.session_cookies_file, await self._context.cookies())
        except OSError as exc:
            log.warning("could not save session cookies: %s", type(exc).__name__)

    async def stop(self) -> None:
        if self._context:
            await self._context.close()
        if self._playwright:
            await self._playwright.stop()

    async def apply_config(self, new_config: Config) -> dict:
        async with self._lock:
            old_config = self.config
            restart_needed = fields_needing_restart(old_config, new_config)
            self.config = replace(new_config, **{field: getattr(old_config, field) for field in restart_needed})
            self.states, changed = merge_states(self.states, old_config.sites, self.config.sites)
            removed = sorted({site.name for site in old_config.sites} - {site.name for site in self.config.sites})
            for name in changed + removed:
                await self._close_login_tab(name)
        self._wake.set()
        log.info("config applied changed=%s removed=%s restart_needed=%s", changed, removed, restart_needed)
        return {"changed": changed, "removed": removed, "restart_needed": restart_needed}

    async def run_forever(self) -> None:
        loop = asyncio.get_running_loop()
        next_full_refresh = loop.time()
        while True:
            if loop.time() >= next_full_refresh:
                await self.refresh_all()
                next_full_refresh = loop.time() + self.config.refresh_interval_seconds
            else:
                await self.refresh_pending()
                await self.recheck_login_needed()
            await self._sleep(seconds_until_next_check(
                seconds_until_full_refresh=next_full_refresh - loop.time(),
                login_recheck_seconds=self.config.login_recheck_seconds,
                waiting_for_login=self._waiting_for_login(),
            ))

    async def _sleep(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
        self._wake.clear()

    async def refresh_all(self) -> None:
        await self._refresh_many(site.name for site in self.config.sites)

    async def refresh_pending(self) -> None:
        await self._refresh_many(name for name, state in self.states.items() if state.status == STATUS_PENDING)

    async def _refresh_many(self, names) -> None:
        # A site with an open login tab is watched by recheck_login_needed instead, so it gets no new tab.
        paused = self._refreshes_paused()
        for name in list(names):
            if name in self._login_tabs:
                continue
            if paused:
                log.info("refresh deferred while logging in site=%s", name)
                continue
            await self.refresh(name)
        await self._focus_login_tab()

    def _refreshes_paused(self) -> bool:
        loop = asyncio.get_running_loop()
        tab_ages = [loop.time() - tab.opened_at for tab in self._login_tabs.values()]
        return should_pause_refreshes(tab_ages, self.config.login_pause_seconds)

    async def _focus_login_tab(self) -> None:
        if not self._login_tabs:
            return
        newest = max(self._login_tabs.values(), key=lambda tab: tab.opened_at)
        try:
            await newest.page.bring_to_front()
        except Exception:  # the tab may have been closed by hand; recheck_login_needed forgets it
            pass

    async def recheck_login_needed(self) -> None:
        for site in sites_awaiting_login(self.config.sites, self.states, set(self._login_tabs)):
            if await self._login_finished(site):
                await self.refresh(site.name)

    def _waiting_for_login(self) -> bool:
        return bool(sites_awaiting_login(self.config.sites, self.states, set(self._login_tabs)))

    async def _login_finished(self, site: Site) -> bool:
        tab = self._login_tabs.get(site.name)
        if tab and tab.page.is_closed():
            del self._login_tabs[site.name]
            tab = None
        if site.check:
            return await self._probe_logged_in(site)
        if tab:
            return not is_login_url(tab.page.url, site.login_url_patterns)
        return False

    async def _probe_logged_in(self, site: Site) -> bool:
        # A plain request instead of a tab, so the browser you are logging in with is left alone.
        async with self._lock:
            try:
                response = await self._context.request.get(site.check.url, max_redirects=0)
            except Exception as exc:  # a failed probe means "not yet"; the next full refresh reports errors
                log.info("login probe failed site=%s error=%s", site.name, type(exc).__name__)
                return False
        logged_in = response.status == site.check.expect_status
        log.info("login probe site=%s status=%d logged_in=%s", site.name, response.status, logged_in)
        return logged_in

    async def refresh(self, name: str) -> SiteState:
        site = self.config.site(name)
        async with self._lock:
            await self._close_login_tab(name)
            page = await self._context.new_page()
            try:
                state = await self._refresh_site(site, page)
            except Exception as exc:  # one broken site must not stop the loop
                state = SiteState(site=name, status=STATUS_ERROR, error=type(exc).__name__ + ": " + str(exc)[:200],
                                  refreshed_at=_now())
            if state.status == STATUS_LOGIN_NEEDED:
                self._login_tabs[name] = LoginTab(page=page, opened_at=asyncio.get_running_loop().time())
                log.info("login tab left open site=%s", name)
            else:
                await page.close()
            self.states[name] = state
            await self._persist_session_cookies()
            log.info("refreshed site=%s status=%s", name, state.status)
            return state

    async def _close_login_tab(self, name: str) -> None:
        tab = self._login_tabs.pop(name, None)
        if tab and not tab.page.is_closed():
            await tab.page.close()

    async def _refresh_site(self, site: Site, page: Page) -> SiteState:
        captured: dict[str, str] = {}
        if site.credential.type == "request_header":
            page.on("request", lambda request: _capture_header(request, site, captured))
        await page.goto(site.url, wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT_MS)
        await page.wait_for_timeout(self.config.settle_seconds * 1000)
        value = await self._read_value(page, site, captured)
        check_status = await self._check(page, site)
        status = resolve_status(
            final_url=page.url,
            login_patterns=site.login_url_patterns,
            check_status=check_status,
            expected_status=site.check.expect_status if site.check else 200,
            value=value,
        )
        return SiteState(
            site=site.name,
            status=status,
            value=value,
            header=ready_header(site.credential, value) if value else None,
            refreshed_at=_now(),
            final_url=_without_query(page.url),
        )

    async def _read_value(self, page: Page, site: Site, captured: dict[str, str]) -> str:
        credential = site.credential
        if credential.type == "cookie":
            cookies = await self._context.cookies([site.url])
            return cookie_header(cookies, credential.names)
        if credential.type == "local_storage":
            return await page.evaluate("key => window.localStorage.getItem(key) || ''", credential.key)
        if credential.type == "session_storage":
            return await page.evaluate("key => window.sessionStorage.getItem(key) || ''", credential.key)
        return captured.get("value", "")

    async def _check(self, page: Page, site: Site) -> Optional[int]:
        if not site.check:
            return None
        response = await page.request.get(site.check.url, max_redirects=0)
        return response.status


def _capture_header(request, site: Site, captured: dict[str, str]) -> None:
    pattern = site.credential.url_pattern
    if pattern and not re.search(pattern, request.url):
        return
    value = request.headers.get(site.credential.header.lower())
    if value:
        captured["value"] = value


def _without_query(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def seconds_until_next_check(seconds_until_full_refresh: float, login_recheck_seconds: int,
                             waiting_for_login: bool) -> float:
    remaining = max(0.0, seconds_until_full_refresh)
    if waiting_for_login and login_recheck_seconds > 0:
        return min(remaining, login_recheck_seconds)
    return remaining


def sites_awaiting_login(sites: tuple[Site, ...], states: dict[str, SiteState],
                         sites_with_login_tab: set[str] = frozenset()) -> list[Site]:
    return [
        site for site in sites
        if states[site.name].status == STATUS_LOGIN_NEEDED and (site.check or site.name in sites_with_login_tab)
    ]


def should_pause_refreshes(login_tab_ages: list[float], login_pause_seconds: int) -> bool:
    return any(age < login_pause_seconds for age in login_tab_ages)


def fields_needing_restart(old: Config, new: Config) -> list[str]:
    return [field for field in RESTART_ONLY_FIELDS if getattr(old, field) != getattr(new, field)]


def merge_states(states: dict[str, SiteState], old_sites: tuple[Site, ...],
                 new_sites: tuple[Site, ...]) -> tuple[dict[str, SiteState], list[str]]:
    old_by_name = {site.name: site for site in old_sites}
    merged: dict[str, SiteState] = {}
    changed: list[str] = []
    for site in new_sites:
        if old_by_name.get(site.name) == site and site.name in states:
            merged[site.name] = states[site.name]
            continue
        merged[site.name] = SiteState(site=site.name)
        changed.append(site.name)
    return merged, changed
