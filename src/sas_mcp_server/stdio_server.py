#!/usr/bin/env python3
# Copyright © 2025, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""
Stdio MCP Server for SAS Viya.

Authenticates via OAuth 2.0. The sources below are tried in order; the first one
that yields a *usable* token wins. A cached token counts as usable only if it
is present and not expired — an expired token is skipped rather than served, so
a stale cache never shadows a valid one. When a cache's access token is expired
but it still holds a refresh token, the refresh token is exchanged for a fresh
access token, which is written back to the same cache before use.

  1. This endpoint's own login, stored by this project's zero-prereq login
     helper (``uv run sas-mcp-login --endpoint <URL>``) in
     ``~/.sas-mcp-server/credentials.json`` under the endpoint's URL. The
     helper runs Authorization Code + PKCE against the built-in ``vscode``
     OAuth client. When this login exists it is the only cached source used:
     neither of the next two records which deployment issued it, so neither
     may stand in for it once it has expired or been revoked.

  2. Token cached by the SAS Viya CLI's ``sas-viya auth loginCode`` command.
     Default location: ``~/.sas/credentials.json`` (override the parent dir
     with the ``SAS_CLI_CONFIG`` env var).

  3. The helper file's legacy ``Default`` block, written by older versions of
     the helper: when it is recorded as belonging to this endpoint, or when it
     is not recorded at all and the file holds no other endpoint's login.

  4. Native device-code flow against ``/SASLogon/oauth/device_authorization``.
     Used only when no cached credentials exist. Works on Viya instances
     whose admins have not enabled CSRF protection on the device endpoint
     and whose OAuth client is registered with the device-code grant type.

Password grant has been removed: it requires a password in plaintext on disk,
OAuth 2.1 deprecates it, and it does not work for confidential OAuth clients
(SAS Logon rejects empty client secrets with ``invalid_client``).
"""

import contextlib
import os
import sys
import time
import webbrowser
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock

import httpx
from dotenv import load_dotenv
from fastmcp import Context, FastMCP
from mcp.server.runner import serve_loop

from .config import AUTH_ENABLED, CLIENT_ID, SERVER_NAME, SSL_VERIFY, VIYA_ENDPOINT
from .credentials_store import endpoint_keys, load_blocks, normalize_endpoint, update_block
from .exceptions import AuthenticationError
from .governance import install_governance
from .helpers.telemetry_helpers import server_version
from .http_debug import install_http_debug
from .prompts import register_prompts
from .telemetry import install_telemetry
from .token_info import set_token_renewer
from .tool_rename import install_tool_rename
from .tools import TOOL_TIERS, register_tools
from .user_log import install_user_log
from .viya_client import announce_startup, logger, raise_for_viya_status
from .viya_utils import shutdown_session_cache

load_dotenv()

SAS_CLI_CONFIG = os.getenv("SAS_CLI_CONFIG", "")
DEVICE_AUTH_URL = f"{VIYA_ENDPOINT}/SASLogon/oauth/device_authorization"
TOKEN_URL = f"{VIYA_ENDPOINT}/SASLogon/oauth/token"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"

# OAuth client that minted each cache's tokens — needed to refresh them. The
# SAS Viya CLI uses ``sas.cli`` and ``sas-mcp-login`` uses ``vscode``; both are
# overridable for sites that registered different public clients.
SAS_CLI_CLIENT_ID = os.getenv("SAS_CLI_CLIENT_ID", "sas.cli")
HELPER_CLIENT_ID = os.getenv("AUTH_HELPER_CLIENT_ID", "vscode")
# Treat a token as expired this many seconds early, so we refresh before a call
# in flight can race the real expiry.
TOKEN_EXPIRY_SKEW = 60


def _sas_cli_credentials_path() -> Path:
    """Location of the access token cached by ``sas-viya auth loginCode``."""
    base = Path(SAS_CLI_CONFIG) if SAS_CLI_CONFIG else Path.home()
    return base / ".sas" / "credentials.json"


def _helper_credentials_path() -> Path:
    """Location of the access token cached by ``sas-mcp-login``."""
    return Path.home() / ".sas-mcp-server" / "credentials.json"


def _read_credentials_file(path: Path) -> dict:
    """Parse the credentials file *path* once.

    Returns ``{}`` if it is missing, and (with a warning) if it is unreadable, in another
    encoding or not a JSON object, so a damaged file falls through to the next source.
    Invalid JSON is read once more after a short pause first: another server may be
    rewriting the file in place at that moment (when a rename is not possible), and a
    half-written file must not send this tool call to the interactive login.
    """
    for attempt in (1, 2):
        try:
            return load_blocks(path)
        except UnicodeDecodeError as exc:
            logger.warning("Could not read credentials at %s: %s", path, exc)
            return {}
        except ValueError as exc:
            if attempt == 1:
                time.sleep(0.2)
                continue
            logger.warning("Could not read credentials at %s: %s", path, exc)
            return {}
        except OSError as exc:
            logger.warning("Could not read credentials at %s: %s", path, exc)
            return {}
    return {}  # pragma: no cover - the loop always returns


def _load_credentials(path: Path, key: str = "Default", data: dict | None = None) -> dict | None:
    """Return the *key* credential block from *path*, or ``None``.

    *key* is ``Default`` or a normalised endpoint URL. A missing endpoint block
    is normal (the user has not logged in to that deployment), so it is not
    logged as a warning. Pass *data* (from :func:`_read_credentials_file`) to
    avoid reading the file again.
    """
    if data is None:
        data = _read_credentials_file(path)
    block = data.get(key)
    if isinstance(block, dict):
        return block
    if block is not None or (key == "Default" and data):
        log = logger.warning if key == "Default" else logger.debug
        log("Could not read credentials at %s: no usable %r block", path, key)
    return None


def _token_expired(creds: dict, skew_seconds: int = TOKEN_EXPIRY_SKEW) -> bool:
    """Whether the cached token is at or past its expiry (minus a safety skew).

    A missing or unparseable ``expiry`` is treated as *not* expired, so caches
    that never recorded one keep working exactly as before.
    """
    raw = creds.get("expiry")
    if not raw:
        return False
    try:
        expiry = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return False
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=UTC)
    return datetime.now(UTC) >= expiry - timedelta(seconds=skew_seconds)


def _read_cached_token(path: Path, key: str = "Default", data: dict | None = None) -> str | None:
    """Return a *non-expired* ``access-token`` of block *key* in *path*, or ``None``.

    An expired token returns ``None`` so the caller falls through to a refresh
    or the next credential source instead of serving a token Viya will 401.
    """
    creds = _load_credentials(path, key, data)
    if creds is None:
        return None
    token = creds.get("access-token")
    if not token or not isinstance(token, str):
        logger.warning("No access-token in credentials at %s", path)
        return None
    if _token_expired(creds):
        logger.info("Cached token at %s is expired; will refresh or fall back", path)
        return None
    logger.info("Loaded access token from %s", path)
    return token


def _native_device_code_token() -> str:
    """Run RFC 8628 device flow directly against SAS Logon."""
    init = httpx.post(
        DEVICE_AUTH_URL,
        auth=(CLIENT_ID, ""),
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        data={"client_id": CLIENT_ID, "scope": "openid"},
        verify=SSL_VERIFY,
        timeout=15.0,
    )
    if init.status_code == 403 and "CSRF" in init.text:
        raise AuthenticationError(
            "Viya rejected the device-authorization request (CSRF protection "
            "on /SASLogon/oauth/device_authorization). Run either "
            "`sas-viya auth loginCode` (writes ~/.sas/credentials.json) or "
            f"`uv run sas-mcp-login --endpoint {VIYA_ENDPOINT}` "
            "(writes ~/.sas-mcp-server/credentials.json) and re-launch this server."
        )
    raise_for_viya_status(init)
    flow = init.json()

    verification_uri = flow.get("verification_uri_complete") or flow["verification_uri"]
    user_code = flow["user_code"]
    expires_in = int(flow.get("expires_in", 1800))
    interval = max(int(flow.get("interval", 5)), 5)

    msg = (
        f"\n[sas-mcp-server] To authenticate, open:\n  {verification_uri}\n"
        f"and enter code: {user_code}\n"
    )
    logger.info(msg)
    print(msg, file=sys.stderr, flush=True)
    with contextlib.suppress(Exception):
        webbrowser.open(verification_uri, new=2)

    deadline = time.time() + expires_in
    while time.time() < deadline:
        time.sleep(interval)
        poll = httpx.post(
            TOKEN_URL,
            auth=(CLIENT_ID, ""),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": DEVICE_GRANT,
                "device_code": flow["device_code"],
                "client_id": CLIENT_ID,
            },
            verify=SSL_VERIFY,
            timeout=15.0,
        )
        if poll.status_code == 200:
            return poll.json()["access_token"]
        try:
            err = poll.json().get("error")
        except Exception:
            err = None
        if err == "authorization_pending":
            continue
        if err == "slow_down":
            interval += 5
            continue
        raise AuthenticationError(
            f"Device-code authentication failed: {err or poll.text[:200]}"
        )
    raise AuthenticationError("Device-code authentication timed out")


def _refresh_access_token(refresh_token: str, client_id: str) -> dict | None:
    """Exchange a refresh token for a fresh token set, or ``None`` on failure.

    Best-effort: a wrong client, a revoked or expired refresh token, or a
    network error all return ``None`` so the caller falls through cleanly.
    """
    try:
        resp = httpx.post(
            TOKEN_URL,
            auth=(client_id, ""),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": client_id,
            },
            verify=SSL_VERIFY,
            timeout=15.0,
        )
    except httpx.HTTPError as exc:
        logger.warning("Token refresh request failed: %s", exc)
        return None
    if resp.status_code != 200:
        logger.info(
            "Token refresh rejected (HTTP %s) for client %s", resp.status_code, client_id
        )
        return None
    try:
        return resp.json()
    except ValueError:
        return None


def _write_credentials(
    path: Path,
    access_token: str,
    refresh_token: str,
    expires_in: int,
    key: str = "Default",
    *,
    endpoint: str | None = None,
) -> None:
    """Persist a refreshed token set in the same shape ``sas-mcp-login`` writes.

    Only block *key* is replaced; the other blocks in the file are kept. When
    *endpoint* is given it is recorded in the block, binding it to that deployment.
    The Windows ACL is restricted only on our own cache, never on the SAS Viya CLI's.
    """
    expiry = (datetime.now(UTC) + timedelta(seconds=expires_in)).isoformat()
    block = {
        "access-token": access_token,
        "refresh-token": refresh_token,
        "expiry": expiry,
    }
    if endpoint:
        block["endpoint"] = endpoint
    try:
        update_block(path, key, block, harden=path == _helper_credentials_path())
    except (OSError, ValueError) as exc:
        logger.warning("Could not write refreshed credentials to %s: %s", path, exc)


def _refresh_cached_token(
    path: Path, client_id: str, key: str = "Default", *, endpoint: str | None = None, data: dict | None = None
) -> str | None:
    """Refresh the token in block *key* of *path* and return the new access token.

    Returns ``None`` if there is no refresh token or the exchange fails. A
    refresh that succeeds against this server's token endpoint proves the block
    belongs to this deployment, so *endpoint*, when given, is recorded in it.
    """
    creds = _load_credentials(path, key, data)
    if creds is None:
        return None
    refresh_token = creds.get("refresh-token")
    if not refresh_token or not isinstance(refresh_token, str):
        return None
    tokens = _refresh_access_token(refresh_token, client_id)
    if not tokens or not tokens.get("access_token"):
        return None
    # SAS Logon may or may not rotate the refresh token; keep the old one if not.
    new_refresh = tokens.get("refresh_token") or refresh_token
    _write_credentials(
        path, tokens["access_token"], new_refresh, int(tokens.get("expires_in", 0)), key, endpoint=endpoint
    )
    logger.info("Refreshed access token and updated cache at %s", path)
    return tokens["access_token"]


_warned: set[str] = set()


def _warn_once(msg: str, *args: str) -> None:
    """Log a warning once per process; tokens are resolved on every tool call."""
    text = msg % args
    if text not in _warned:
        _warned.add(text)
        logger.warning(text)


def _legacy_default_usable(data: dict, path: Path, endpoint: str) -> bool:
    """Whether the legacy ``Default`` block in *data* (the parsed *path*) may be used for *endpoint*.

    Never when the file has a block for *endpoint* itself: the user has logged in
    here, so another deployment's legacy token must not stand in for a login that
    expired or was revoked. A block recorded as belonging to another deployment
    (or with an unreadable record) is never sent here either.

    An unrecorded block is used as before, with a warning that it is not bound, but
    only while the file holds no other endpoint's login. Once it does, the user runs
    several deployments, and the unrecorded token (and its refresh token) could
    belong to any of them: sending it here would hand one deployment's credentials
    to another. SAS Logon's tokens do not tell: their issuer is SAS Logon's internal
    address, not the deployment's.
    """
    if isinstance(data.get(endpoint), dict):
        return False
    creds = data.get("Default")
    if not isinstance(creds, dict):
        return False
    bound = creds.get("endpoint")
    if bound not in (None, "") and (not isinstance(bound, str) or normalize_endpoint(bound) != endpoint):
        _warn_once(
            "Ignoring the legacy 'Default' token in %s: it was issued for %s, not %s. "
            "Run `sas-mcp-login --endpoint %s` to store a login for this endpoint.",
            str(path), str(bound), endpoint, endpoint,
        )
        return False
    others = [k for k in endpoint_keys(data) if k != endpoint]
    if bound in (None, "") and others:
        _warn_once(
            "Ignoring the legacy 'Default' token in %s: it is not bound to an endpoint, and the file "
            "also holds logins for %s, so it may have been issued by another deployment. "
            "Run `sas-mcp-login --endpoint %s` to store a login for this endpoint.",
            str(path), ", ".join(others), endpoint,
        )
        return False
    if bound in (None, ""):
        _warn_once(
            "Using the legacy 'Default' token in %s, which is not bound to an endpoint. "
            "Run `sas-mcp-login --endpoint %s` to store a login for this endpoint.",
            str(path), endpoint,
        )
    return True


def _token_sources(
    files: dict[Path, dict], endpoint: str
) -> tuple[tuple[Path, str, str, bool], ...]:
    """The cached credential sources for *endpoint*, in the order they are tried.

    Each is (file, OAuth client, block, whether it is the helper's legacy Default
    block). *files* caches each parsed file; the helper's is read here.
    """
    helper = _helper_credentials_path()
    if helper not in files:
        files[helper] = _read_credentials_file(helper)
    if isinstance(files[helper].get(endpoint), dict):
        # The user logged in to this deployment: use that login and nothing else. The SAS
        # Viya CLI cache and the legacy Default block do not record their deployment, so
        # they must not stand in when this login has expired or been revoked.
        return ((helper, HELPER_CLIENT_ID, endpoint, False),)
    return (
        (_sas_cli_credentials_path(), SAS_CLI_CLIENT_ID, "Default", False),
        (helper, HELPER_CLIENT_ID, "Default", True),
    )


def _get_viya_token() -> str:
    if not AUTH_ENABLED:
        return ""
    endpoint = normalize_endpoint(VIYA_ENDPOINT)
    files: dict[Path, dict] = {}  # each file parsed once per call
    for path, client_id, key, legacy_default in _token_sources(files, endpoint):
        if path not in files:
            files[path] = _read_credentials_file(path)
        data = files[path]
        if legacy_default and not _legacy_default_usable(data, path, endpoint):
            continue
        # A legacy block that refreshes against this server is proven to belong to this endpoint,
        # so record that in it; every other block is either keyed by its endpoint or not ours.
        bind = endpoint if legacy_default else None
        token = _read_cached_token(path, key, data)
        if token:
            return token
        # Present-but-expired (or absent access token): try a refresh before
        # giving up on this source and moving to the next.
        token = _refresh_cached_token(path, client_id, key, endpoint=bind, data=data)
        if token:
            return token
    logger.warning(
        "No usable cached credentials for %s; attempting native device-code flow. "
        "Run `sas-mcp-login --endpoint %s` to store a login for it.",
        endpoint, endpoint,
    )
    return _native_device_code_token()


_renew_lock = Lock()
_last_renewal: tuple[str, str] | None = None


def _renew_viya_token(current_token: str) -> str | None:
    """Renew only the cached login used by this request, coalescing concurrent renewals."""
    global _last_renewal
    if not AUTH_ENABLED:
        return None
    endpoint = normalize_endpoint(VIYA_ENDPOINT)
    with _renew_lock:
        files: dict[Path, dict] = {}
        for path, client_id, key, legacy_default in _token_sources(files, endpoint):
            if path not in files:
                files[path] = _read_credentials_file(path)
            data = files[path]
            if legacy_default and not _legacy_default_usable(data, path, endpoint):
                continue
            creds = _load_credentials(path, key, data)
            if creds is None:
                continue
            cached = creds.get("access-token")
            if _last_renewal == (current_token, cached) and isinstance(cached, str) and not _token_expired(creds):
                return cached
            if cached != current_token:
                continue
            bind = endpoint if legacy_default else None
            fresh = _refresh_cached_token(path, client_id, key, endpoint=bind, data=data)
            if fresh:
                _last_renewal = (current_token, fresh)
            return fresh
    return None


async def _stdio_get_token(ctx: Context) -> str:
    return _get_viya_token()


@asynccontextmanager
async def _lifespan(server: FastMCP) -> AsyncIterator[dict]:
    """Tear down warm compute sessions when the server stops."""
    try:
        yield {}
    finally:
        await shutdown_session_cache()


SERVER_VERSION = server_version()
announce_startup("stdio", SERVER_VERSION)
if not AUTH_ENABLED:
    logger.warning(
        "VIYA_AUTH=false: SASLogon authentication is disabled; "
        "Viya API calls are sent without Authorization headers"
    )
mcp = FastMCP(SERVER_NAME, version=SERVER_VERSION, lifespan=_lifespan)
if AUTH_ENABLED:
    # submit_batch_job renews a token that may not outlast the job (see token_info).
    set_token_renewer(_renew_viya_token)
# Opt-in tool renaming (no-op unless MCP_TOOL_RENAME is set); outermost, so a
# call under a public name is translated back before anything else sees it.
_tool_rename = install_tool_rename(mcp)
# Each tool call logs the Viya user it runs as (see user_log).
_tool_token = install_user_log(mcp, _stdio_get_token)
register_tools(mcp, _tool_token)
if _tool_rename is not None:
    _tool_rename.bind(TOOL_TIERS)
# Opt-in telemetry (no-op unless COLLECTION_MODE is enabled).
install_telemetry(mcp, "stdio")
# Opt-in catalog privacy gate (no-op unless MCP_GOVERNANCE_PRIVACY is set).
install_governance(mcp, _tool_token)
install_http_debug()
register_prompts(mcp)


def _serve_handshake_era(server: FastMCP) -> None:
    """Serve stdio connections in the 2025 handshake protocol era only.

    The MCP SDK's ``Server.run`` lets a connection's first request decide its
    protocol era, for good: a request carrying the 2026-07-28 ``_meta``
    envelope locks it to that era, where ``initialize`` is refused with -32022.
    GitHub Copilot opens with an enveloped ``server/discover`` probe but speaks
    only up to 2025-11-25, so its ``initialize`` fallback on the same pipe was
    refused and it never connected (issue #85).

    ``serve_loop`` is the SDK's handshake-only driver, the one its HTTP session
    manager uses. With it the probe gets "method not found", as from any server
    that predates 2026-07-28, and the client falls back to ``initialize``. A
    stdio server gains nothing from the 2026 era: one client, one process.
    """
    low_level = server._mcp_server

    async def run(read_stream, write_stream, initialization_options, raise_exceptions: bool = False) -> None:
        async with low_level.lifespan(low_level) as lifespan_state:
            await serve_loop(
                low_level,
                read_stream,
                write_stream,
                lifespan_state=lifespan_state,
                init_options=initialization_options,
                raise_exceptions=raise_exceptions,
            )

    low_level.run = run  # type: ignore[method-assign]


_serve_handshake_era(mcp)


def main() -> None:
    """Run the MCP server in stdio mode."""
    # No startup banner: FastMCP prints it to stderr, and a programmatic driver
    # that doesn't drain stderr deadlocks on the filled pipe before the first
    # MCP message. Diagnostics still log normally.
    mcp.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
