# session-keeper

Keeps browser logins alive and hands their credentials to AI agents over MCP.

A Chromium with a persistent profile runs inside the container. You log in to each site once, by hand, through a
web VNC (noVNC). Every few minutes the keeper opens each configured site in that browser, so the site rotates its own
session tokens, then reads the credential the way the config says (cookie, localStorage, sessionStorage, or a request
header) and serves it from an MCP endpoint. Nothing here knows about any particular site: sites are config.

```
your browser ──► http://localhost:6080/vnc.html   (noVNC: log in by hand, SSO + 2FA)
AI agent     ──► http://localhost:8787/mcp/       (MCP, streamable HTTP, bearer token)
anyone local ──► http://localhost:8787/healthz    (per-site status, no credentials)
```

## Run

```sh
mkdir -p config && cp config.example.yaml config/config.yaml   # list your sites
cp .env.example .env                        # set SESSION_KEEPER_TOKEN and VNC_PASSWORD
docker compose up -d --build
open http://localhost:6080/vnc.html         # password: VNC_PASSWORD
```

When a site needs login, its tab stays open in the noVNC window on the login page; log in there. While that tab is
younger than `login_pause_seconds`, other sites' refreshes are deferred so no tab pops up while you type. The keeper
notices the login without opening another tab: a site with a `check` has its check URL probed every
`login_recheck_seconds`; a site without one is done once its login tab leaves the login page. It is then refreshed and
its tab closed. `GET /healthz` turns from `login_needed` to `ok` per site.

The login lives in the `profile` Docker volume and survives restarts. Cookies without an expiry date, which Chromium
drops on exit, are saved after every refresh to `/data/session-cookies.json` (mode 600) and restored on start.
`docker compose down -v` deletes both.

## Config

The config is `config/config.yaml`. The folder, not the file, is mounted: many editors save by replacing the
file, which a single-file mount would not follow. Edits apply within `config_watch_seconds`, or at once with the
`reload_config` tool, without restarting the browser.

```yaml
refresh_interval_seconds: 300   # how often every site is reopened
settle_seconds: 5               # wait after page load before reading the credential
login_recheck_seconds: 30       # while a site needs login, probe it this often (0 = off)
login_pause_seconds: 300       # defer other refreshes while a login tab is this young (0 = never)
config_watch_seconds: 5        # reload config/config.yaml when it changes (0 = off)
allowed_hosts: [localhost, 127.0.0.1, "::1"]   # Host headers accepted; ["*"] = any
sites:
  - name: grafana               # what agents ask for
    url: https://grafana.example.com/        # page opened on every refresh
    check:                                   # optional: a URL that must answer expect_status
      url: https://grafana.example.com/api/user
      expect_status: 200
    login_url_patterns: [accounts.google.com, /login]   # optional; a redirect here = login needed
    credential:
      type: cookie              # cookie | local_storage | session_storage | request_header
```

| `credential.type` | Extra fields | Returned `header` |
|---|---|---|
| `cookie` | `names` (optional: only these cookies) | `Cookie: a=1; b=2` |
| `local_storage` / `session_storage` | `key` (required), `header_template` (optional, e.g. `Authorization: Bearer {value}`) | from the template, else none |
| `request_header` | `header` (required), `url_pattern` (optional regex on request URLs) | `<header>: <value>`, captured from the page's own requests |

Cookies are read for the site's URL, so parent-domain cookies (for example a GCP IAP cookie on `.example.com`) are
included.

## MCP tools

| Tool | Returns |
|---|---|
| `list_sites()` | every site's `status`, `refreshed_at`, `final_url`, `error`; no credentials |
| `get_credential(site)` | the same plus `value` (raw credential) and `header` (ready-to-send header line); both are empty unless `status` is `ok` |
| `refresh(site)` | refreshes one site now; returns its status without the credential |
| `reload_config()` | re-reads `config/config.yaml` without restarting the browser; returns `changed`, `removed` and `restart_needed`, or the error if the file is invalid |

`status` is `ok`, `login_needed` (redirected to a login page, check failed, or no credential found), `error`, or
`pending` (not refreshed yet). Only use a credential whose status is `ok`.

Client config, for example in Claude Code:

```sh
claude mcp add --transport http session-keeper http://localhost:8787/mcp/ \
  --header "Authorization: Bearer $SESSION_KEEPER_TOKEN"
```

## Security

- Ports bind to `127.0.0.1` only. noVNC needs `VNC_PASSWORD`; MCP needs `SESSION_KEEPER_TOKEN`. `/healthz` is open
  and shows only site names and statuses.
- Requests whose `Host` header is not in `allowed_hosts` get 403, `/healthz` included. This stops a web page that
  points its own domain at 127.0.0.1 (DNS rebinding) from reaching the API. Add a name here if you call the keeper
  under another host, for example `session-keeper` from another container.
- Credential values are never logged. The browser profile holds live sessions: keep the volume on your machine and
  never bake it into an image.
- The keeper extends sessions for as long as it runs. Check that this is acceptable for each site before adding it.

## Limits

- It cannot do the login for you. When a site's SSO session itself expires, `status` becomes `login_needed`; log in
  again through noVNC.
- While the container is stopped or the machine sleeps, nothing refreshes.
- `profile_dir` and `session_cookies_file` only change on restart; every other setting reloads live.
- Google may challenge sign-ins from this browser. The automation flag is removed, but it is not a regular Chrome.

## Develop

```sh
docker build -t session-keeper:local .
docker run --rm -u root -v "$PWD/tests:/app/tests:ro" session-keeper:local \
  sh -c 'pip install -q pytest==8.3.4 && cd /app && python -m pytest -q -p no:cacheprovider tests'
```
