from __future__ import annotations

import asyncio
import hmac
import logging
import os

import uvicorn
import yaml
from mcp.server.fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from session_keeper.config import ConfigError, load_config
from session_keeper.extract import is_allowed_host
from session_keeper.keeper import SessionKeeper

log = logging.getLogger("session_keeper")

CONFIG_PATH = os.environ.get("SESSION_KEEPER_CONFIG", "/config/config.yaml")
CONFIG_ERRORS = (ConfigError, OSError, ValueError, TypeError, KeyError, yaml.YAMLError)
HOST = os.environ.get("SESSION_KEEPER_HOST", "0.0.0.0")
PORT = int(os.environ.get("SESSION_KEEPER_PORT", "8787"))
TOKEN = os.environ.get("SESSION_KEEPER_TOKEN", "")
HEALTH_PATH = "/healthz"

keeper = SessionKeeper(load_config(CONFIG_PATH))
mcp = FastMCP("session-keeper", stateless_http=True, json_response=True)


@mcp.tool()
def list_sites() -> list[dict]:
    """List configured sites with their session status, without credential values."""
    return [state.public(include_value=False) for state in keeper.states.values()]


@mcp.tool()
def get_credential(site: str) -> dict:
    """Return the latest credential for a site: the raw value and a ready-to-send header line.

    `value` and `header` are filled only when `status` is `ok` (the session was valid at `refreshed_at`).
    """
    keeper.config.site(site)
    return keeper.states[site].public(include_value=True)


@mcp.tool()
async def refresh(site: str) -> dict:
    """Refresh one site now (open it in the browser, re-read the credential) and return its status."""
    state = await keeper.refresh(site)
    return state.public(include_value=False)


@mcp.tool()
async def reload_config() -> dict:
    """Re-read config.yaml without restarting the browser, so no login is lost.

    New and changed sites are refreshed right away; removed sites are dropped. An invalid file is rejected and the
    current config stays. profile_dir and session_cookies_file still need a restart (listed in restart_needed).
    """
    return await reload_config_from_file()


async def reload_config_from_file() -> dict:
    try:
        new_config = load_config(CONFIG_PATH)
    except CONFIG_ERRORS as exc:
        log.warning("config reload rejected: %s: %s", type(exc).__name__, exc)
        return {"reloaded": False, "error": f"{type(exc).__name__}: {exc}"}
    return {"reloaded": True, **await keeper.apply_config(new_config)}


async def watch_config_file() -> None:
    last_seen = _config_mtime()
    while keeper.config.config_watch_seconds > 0:
        await asyncio.sleep(keeper.config.config_watch_seconds)
        current = _config_mtime()
        if current is None or current == last_seen:
            continue
        last_seen = current
        log.info("config file changed, reloading")
        await reload_config_from_file()


def _config_mtime():
    try:
        return os.stat(CONFIG_PATH).st_mtime_ns
    except OSError:  # an editor may be mid-save; try again on the next tick
        return None


@mcp.custom_route(HEALTH_PATH, methods=["GET"])
async def health(_: Request) -> JSONResponse:
    return JSONResponse({state.site: state.status for state in keeper.states.values()})


def guard_requests(app):
    async def guarded(scope, receive, send):
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        # A web page can point its own domain at 127.0.0.1 (DNS rebinding); its requests still carry that Host.
        if not is_allowed_host(headers.get(b"host", b"").decode(), keeper.config.allowed_hosts):
            await JSONResponse({"error": "host not allowed"}, status_code=403)(scope, receive, send)
            return
        if scope["path"] != HEALTH_PATH and not _authorized(headers):
            await JSONResponse({"error": "unauthorized"}, status_code=401)(scope, receive, send)
            return
        await app(scope, receive, send)

    return guarded


def _authorized(headers: dict) -> bool:
    supplied = headers.get(b"authorization", b"").decode()
    return hmac.compare_digest(supplied, f"Bearer {TOKEN}")


async def main() -> None:
    if not TOKEN:
        raise SystemExit("SESSION_KEEPER_TOKEN must be set")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    await keeper.start()
    server = uvicorn.Server(uvicorn.Config(guard_requests(mcp.streamable_http_app()), host=HOST, port=PORT,
                                           log_level="warning"))
    try:
        await asyncio.gather(server.serve(), keeper.run_forever(), watch_config_file())
    finally:
        await keeper.stop()


if __name__ == "__main__":
    asyncio.run(main())
