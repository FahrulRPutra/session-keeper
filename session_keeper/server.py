from __future__ import annotations

import asyncio
import hmac
import logging
import os

import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from session_keeper.config import load_config
from session_keeper.keeper import SessionKeeper

log = logging.getLogger("session_keeper")

CONFIG_PATH = os.environ.get("SESSION_KEEPER_CONFIG", "/config/config.yaml")
HOST = os.environ.get("SESSION_KEEPER_HOST", "0.0.0.0")
PORT = int(os.environ.get("SESSION_KEEPER_PORT", "8787"))
TOKEN = os.environ.get("SESSION_KEEPER_TOKEN", "")
HEALTH_PATH = "/healthz"

config = load_config(CONFIG_PATH)
keeper = SessionKeeper(config)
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
    config.site(site)
    return keeper.states[site].public(include_value=True)


@mcp.tool()
async def refresh(site: str) -> dict:
    """Refresh one site now (open it in the browser, re-read the credential) and return its status."""
    state = await keeper.refresh(site)
    return state.public(include_value=False)


@mcp.custom_route(HEALTH_PATH, methods=["GET"])
async def health(_: Request) -> JSONResponse:
    return JSONResponse({state.site: state.status for state in keeper.states.values()})


def require_token(app):
    async def guarded(scope, receive, send):
        if scope["type"] == "http" and scope["path"] != HEALTH_PATH and not _authorized(scope):
            response = JSONResponse({"error": "unauthorized"}, status_code=401)
            await response(scope, receive, send)
            return
        await app(scope, receive, send)

    return guarded


def _authorized(scope) -> bool:
    headers = dict(scope.get("headers") or [])
    supplied = headers.get(b"authorization", b"").decode()
    return hmac.compare_digest(supplied, f"Bearer {TOKEN}")


async def main() -> None:
    if not TOKEN:
        raise SystemExit("SESSION_KEEPER_TOKEN must be set")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    await keeper.start()
    server = uvicorn.Server(uvicorn.Config(require_token(mcp.streamable_http_app()), host=HOST, port=PORT,
                                           log_level="warning"))
    try:
        await asyncio.gather(server.serve(), keeper.run_forever())
    finally:
        await keeper.stop()


if __name__ == "__main__":
    asyncio.run(main())
