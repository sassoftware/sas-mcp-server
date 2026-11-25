# Copyright © 2025, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""The configuration builder: a page that writes a ``.env``, Helm values or an
MCP client entry for this server.

The same page is served at ``<MCP path>/config`` next to the browser landing
page (both behind ``MCP_LANDING_PAGE``), and is committed as
``examples/config-builder.html`` for opening from a clone:

    python -m sas_mcp_server.config_builder --write examples/config-builder.html

The page is self-contained: no request leaves it, nothing typed into it is
stored or sent, and the server only serves the static document. Its settings
come from :mod:`sas_mcp_server.settings_catalog`, and its tool counts from
registering each tier once, so neither can drift from the code.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import sys
from importlib import resources
from pathlib import Path
from typing import Any

from starlette.responses import HTMLResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from . import settings_catalog

_TEMPLATE = "config_builder.html"
_cache: dict[str, Any] = {}


def tier_summary() -> list[dict[str, Any]]:
    """Each tier's number, title, tool count and read-only tool count.

    Counted by registering each tier on its own throwaway server, the way the
    real server would register it. The shared ``TOOL_TIERS`` map is restored
    afterwards. The registration is synchronous, so in the server's event loop
    nothing can observe the map in between.
    """
    if "tiers" in _cache:
        return _cache["tiers"]
    from fastmcp import FastMCP

    from .tools import TIER_TITLES, TOOL_TIERS, register_tools
    from .tools._access import READ_ONLY_TOOLS
    from .viya_client import logger as tools_logger

    async def no_token(ctx: Any) -> str:
        return ""

    snapshot = dict(TOOL_TIERS)
    level = tools_logger.level
    tools_logger.setLevel(logging.ERROR)  # registering tier 10 alone warns; that's expected here
    tiers: list[dict[str, Any]] = []
    always: set[str] = set()
    try:
        for number in sorted(TIER_TITLES):
            TOOL_TIERS.clear()
            register_tools(FastMCP(f"tier-{number}"), no_token, tiers=[number], read_only=False, apps=False)
            names = sorted(n for n, t in TOOL_TIERS.items() if t == number)
            # A tool registered here but filed under another tier comes with
            # every selection (server_status, filed under Tier 0).
            always.update(n for n, t in TOOL_TIERS.items() if t != number)
            tiers.append({
                "number": number,
                "title": TIER_TITLES[number],
                "tools": len(names),
                "readOnly": sum(1 for n in names if n in READ_ONLY_TOOLS),
            })
    finally:
        TOOL_TIERS.clear()
        TOOL_TIERS.update(snapshot)
        tools_logger.setLevel(level)
    _cache["tiers"] = tiers
    _cache["always"] = {
        "names": sorted(always),
        "tools": len(always),
        "readOnly": sum(1 for n in always if n in READ_ONLY_TOOLS),
    }
    return tiers


def always_registered() -> dict[str, Any]:
    """The tools every tier selection gets, though a tier lists them: names and counts."""
    tier_summary()
    return _cache["always"]


def page_data() -> dict[str, Any]:
    """Everything the page renders from, as one JSON-serialisable dict."""
    return {
        "groups": list(settings_catalog.GROUPS),
        "settings": settings_catalog.as_dicts(),
        "tiers": tier_summary(),
        "always": always_registered(),
    }


def render_page(nonce: str | None = None) -> str:
    """The builder page. With *nonce*, its inline style and scripts carry it, for
    the server's Content-Security-Policy; without, the page is the standalone file."""
    template = resources.files(__package__).joinpath(_TEMPLATE).read_text(encoding="utf-8")
    data = json.dumps(page_data(), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    attr = f' nonce="{nonce}"' if nonce else ""
    return template.replace("{{NONCE}}", attr).replace("{{DATA}}", data)


class ConfigBuilderMiddleware:
    """Pure-ASGI middleware answering ``GET <MCP path>/config`` with the builder.

    Like the landing page, it sits outside the router, before FastMCP's auth
    wrapper. The page is static: it shows no deployment data and accepts nothing.
    Every other request passes through unchanged.
    """

    def __init__(self, app: ASGIApp, *, path: str) -> None:
        self.app = app
        self._path = "/" + path.strip("/") + "/config"

    def _matches(self, scope: Scope) -> bool:
        if scope.get("type") != "http" or scope.get("method") not in ("GET", "HEAD"):
            return False
        path: str = scope.get("path", "")
        root: str = scope.get("root_path", "") or ""
        if root and path.startswith(root):
            path = path[len(root):] or "/"
        return "/" + path.strip("/") == self._path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self._matches(scope):
            await self.app(scope, receive, send)
            return
        nonce = secrets.token_urlsafe(16)
        response = HTMLResponse(
            render_page(nonce),
            headers={
                "Content-Security-Policy": (
                    f"default-src 'none'; style-src 'nonce-{nonce}'; "
                    f"script-src 'nonce-{nonce}'; base-uri 'none'; form-action 'none'"
                ),
                "X-Content-Type-Options": "nosniff",
                "X-Robots-Tag": "noindex, nofollow",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
            },
        )
        await response(scope, receive, send)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the standalone configuration builder page.")
    parser.add_argument("--write", metavar="PATH", help="Write the page to PATH instead of standard output.")
    args = parser.parse_args(argv)
    # The tool modules read the server configuration on import, which requires an
    # endpoint. The page itself never uses it.
    os.environ.setdefault("VIYA_ENDPOINT", "https://viya.example.com")
    page = render_page()
    if args.write:
        Path(args.write).write_text(page, encoding="utf-8", newline="\n")
        print(f"Wrote {args.write}")
    else:
        sys.stdout.write(page)
    return 0


if __name__ == "__main__":
    sys.exit(main())
