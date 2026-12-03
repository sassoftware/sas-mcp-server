# Copyright © 2025, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The configuration builder and the settings catalog it renders from.

Most of these tests keep the catalog honest against the code, .env.sample and
the Helm chart, so the builder can't offer a setting the server doesn't read or
miss one it does.
"""

from __future__ import annotations

import importlib
import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from sas_mcp_server import config_builder, settings_catalog
from sas_mcp_server.config_builder import ConfigBuilderMiddleware, render_page, tier_summary
from sas_mcp_server.settings_catalog import BY_NAME, NOT_SETTINGS, SETTINGS

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "sas_mcp_server"
CHART = ROOT / "deploy" / "helm" / "sas-mcp-server"

_READ = re.compile(
    r"""(?:env_bool|getenv|environ\.get)\(\s*["']([A-Z][A-Z0-9_]+)["']|environ\[\s*["']([A-Z][A-Z0-9_]+)["']\]"""
)


def _names_read_by_the_code() -> set[str]:
    names: set[str] = set()
    for path in SRC.rglob("*.py"):
        if path.name == "settings_catalog.py":
            continue
        for a, b in _READ.findall(path.read_text(encoding="utf-8")):
            names.add(a or b)
    return names


def _sample_keys() -> set[str]:
    text = (ROOT / ".env.sample").read_text(encoding="utf-8")
    return {m for m in re.findall(r"^#?\s?([A-Z][A-Z0-9_]+)=", text, re.M)}


# --- the catalog against the code ---------------------------------------------------


def test_every_variable_the_code_reads_is_in_the_catalog():
    missing = _names_read_by_the_code() - set(BY_NAME) - set(NOT_SETTINGS)
    assert not missing, f"add these to settings_catalog.SETTINGS (or NOT_SETTINGS): {sorted(missing)}"


def test_every_setting_in_the_catalog_is_read_by_the_code():
    stale = set(BY_NAME) - _names_read_by_the_code()
    assert not stale, f"no code reads these any more: {sorted(stale)}"


def test_env_sample_and_catalog_list_the_same_settings():
    sample = _sample_keys() - set(NOT_SETTINGS)
    assert sample - set(BY_NAME) == set(), "in .env.sample but not in the catalog"
    assert set(BY_NAME) - sample == set(), "in the catalog but not documented in .env.sample"


def test_settings_are_well_formed():
    groups = set(settings_catalog.GROUPS)
    for s in SETTINGS:
        assert s.group in groups, s.name
        assert s.kind in {"text", "url", "path", "secret", "bool", "int", "number", "choice", "tiers"}, s.name
        assert set(s.modes) <= {"http", "stdio"} and s.modes, s.name
        if s.kind == "choice":
            assert s.default in s.choices, s.name
        if s.kind == "bool":
            assert s.default in ("true", "false"), s.name
        if s.requires:
            assert BY_NAME[s.requires].kind == "bool", s.name
        assert s.help.endswith("."), s.name
    assert len(BY_NAME) == len(SETTINGS), "duplicate names"


# --- defaults --------------------------------------------------------------------------

# Where config.py stores a setting under another name, or derives it.
_CONFIG_ATTR = {"VIYA_AUTH": "AUTH_ENABLED", "COMPUTE_CONTEXT_NAME": "CONTEXT_NAME", "MCP_SERVER_NAME": "SERVER_NAME"}
_NOT_IN_CONFIG = {"VIYA_ENDPOINT", "MCP_BASE_URL"}  # required; derived from HOST_PORT


@pytest.fixture
def pristine_config(monkeypatch):
    """config.py as it loads with none of the catalog's variables set."""
    for s in SETTINGS:
        monkeypatch.delenv(s.name, raising=False)
    monkeypatch.setenv("VIYA_ENDPOINT", "https://viya.example.com")
    with patch("dotenv.load_dotenv"):
        yield importlib.reload(sys.modules["sas_mcp_server.config"])
    monkeypatch.undo()
    monkeypatch.setenv("VIYA_ENDPOINT", "https://test.viya.com")
    with patch("dotenv.load_dotenv"):
        importlib.reload(sys.modules["sas_mcp_server.config"])


def _as_env_text(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value)


def test_defaults_match_config(pristine_config):
    checked = 0
    for s in SETTINGS:
        attr = _CONFIG_ATTR.get(s.name, s.name)
        if s.name in _NOT_IN_CONFIG or not hasattr(pristine_config, attr):
            continue
        assert _as_env_text(getattr(pristine_config, attr)) == s.default, s.name
        checked += 1
    assert checked >= 30


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("ALLOW_LOCAL_FILE_UPLOAD", "tools/data_ops.py"),
        ("SAS_CLI_CLIENT_ID", "stdio_server.py"),
        ("AUTH_HELPER_CLIENT_ID", "stdio_server.py"),
    ],
)
def test_defaults_of_settings_read_outside_config(name, source):
    text = (SRC / source).read_text(encoding="utf-8")
    literal = re.search(rf'(?:env_bool|getenv)\(\s*"{name}",\s*("?)([^",)]+)\1\)', text)
    assert literal, name
    found = literal.group(2)
    found = {"True": "true", "False": "false"}.get(found, found)
    assert found == BY_NAME[name].default


def test_email_choices_match_config():
    from sas_mcp_server.config import EMAIL_DRAFT_CHOICES

    assert BY_NAME["MCP_EMAIL_DRAFT"].choices == EMAIL_DRAFT_CHOICES


# --- the Helm chart ---------------------------------------------------------------------


def _chart_values() -> dict:
    return yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))


def _lookup(values: dict, dotted: str):
    node = values
    for key in dotted.split("."):
        assert isinstance(node, dict) and key in node, f"values.yaml has no {dotted}"
        node = node[key]
    return node


def test_every_helm_key_exists_in_the_chart():
    values = _chart_values()
    configmap = (CHART / "templates" / "configmap.yaml").read_text(encoding="utf-8")
    for s in SETTINGS:
        if not s.helm:
            continue
        _lookup(values, s.helm)
        if s.helm.split(".")[0] in ("viya", "server", "telemetry") and s.name != "COLLECTION_MODE":
            assert f"{s.name}:" in configmap, f"configmap.yaml does not set {s.name}"


def test_shared_server_defaults_match_the_chart():
    values = _chart_values()
    strict = [s for s in SETTINGS if s.http_default]
    assert strict
    for s in strict:
        assert _as_env_text(_lookup(values, s.helm)) == s.http_default, s.name


# --- the page ------------------------------------------------------------------------------


def test_tier_counts_match_a_full_registration():
    import asyncio

    from fastmcp import Client, FastMCP

    from sas_mcp_server.tools import TOOL_TIERS, register_tools

    before = dict(TOOL_TIERS)
    tiers = tier_summary()
    assert dict(TOOL_TIERS) == before, "tier_summary must leave TOOL_TIERS as it found it"

    async def count() -> int:
        mcp = FastMCP("all")

        async def tok(ctx):
            return ""

        register_tools(mcp, tok, tiers=[t["number"] for t in tiers], read_only=False, apps=False)
        async with Client(mcp) as client:
            return len(await client.list_tools())

    tier8 = next(t for t in tiers if t["number"] == 8)["tools"]
    assert sum(t["tools"] for t in tiers) - tier8 == asyncio.run(count())


def test_tools_every_selection_gets_are_counted_once():
    """server_status comes with any MCP_TIERS selection but is filed under Tier 0."""
    import asyncio

    from fastmcp import Client, FastMCP

    from sas_mcp_server.tools import register_tools

    always = config_builder.always_registered()
    assert always["names"] == ["server_status"]
    tier3 = next(t for t in tier_summary() if t["number"] == 3)

    async def count() -> int:
        mcp = FastMCP("tier-3")

        async def tok(ctx):
            return ""

        register_tools(mcp, tok, tiers=[3], read_only=False, apps=False)
        async with Client(mcp) as client:
            return len(await client.list_tools())

    assert tier3["tools"] + always["tools"] == asyncio.run(count())


def test_the_committed_standalone_page_is_current():
    committed = (ROOT / "examples" / "config-builder.html").read_text(encoding="utf-8")
    assert committed == render_page(), (
        "regenerate it: python -m sas_mcp_server.config_builder --write examples/config-builder.html"
    )


def test_the_page_loads_nothing_and_embeds_its_data():
    page = render_page()
    assert not re.search(r"""<(link|img|iframe)\b|\bsrc=|@import|url\(""", page)
    data = json.loads(re.search(r'id="builder-data">(.*?)</script>', page, re.S).group(1).replace("<\\/", "</"))
    assert [s["name"] for s in data["settings"]] == [s.name for s in SETTINGS]
    assert "nonce=" not in page


def test_a_nonce_reaches_every_inline_style_and_script():
    page = render_page("abc")
    assert page.count('nonce="abc"') == 2
    assert "style=" not in page.split("<body>", 1)[1], "inline style attributes are blocked by the CSP"


# --- serving ------------------------------------------------------------------------------


def _app() -> TestClient:
    async def fallthrough(request):
        return PlainTextResponse("mcp", status_code=401)

    app = Starlette(routes=[Route("/{path:path}", fallthrough, methods=["GET", "POST", "HEAD"])])
    return TestClient(ConfigBuilderMiddleware(app, path="/mcp"))


def test_the_builder_is_served_next_to_the_mcp_endpoint():
    client = _app()
    page = client.get("/mcp/config")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    nonce = re.search(r"'nonce-([^']+)'", page.headers["content-security-policy"]).group(1)
    assert page.text.count(f'nonce="{nonce}"') == 2
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert client.get("/mcp/config/").status_code == 200


@pytest.mark.parametrize(("method", "path"), [("POST", "/mcp/config"), ("GET", "/mcp"), ("GET", "/config")])
def test_everything_else_passes_through(method, path):
    assert _app().request(method, path).text == "mcp"


def test_landing_page_links_to_the_builder():
    from sas_mcp_server.landing import _config_href

    # Relative to the page, so a stripped proxy prefix or a Connect root_path
    # (the browser at https://connect.example.com/connect/sas-mcp/mcp) still lands
    # next to the MCP endpoint.
    assert _config_href("/mcp") == "mcp/config"
    assert _config_href("/connect/sas-mcp/mcp") == "mcp/config"
    assert _config_href("/mcp/") == "config"
    assert _config_href("") == "config"


def test_the_landing_link_reaches_the_builder_under_a_root_path():
    from urllib.parse import urljoin

    from sas_mcp_server.landing import _config_href

    for page in ("https://connect.example.com/connect/sas-mcp/mcp", "https://viya.example.com/sas-mcp/mcp/"):
        assert urljoin(page, _config_href(page.split(".com", 1)[1])) == page.rstrip("/") + "/config"


def test_cli_writes_the_page(tmp_path):
    target = tmp_path / "builder.html"
    assert config_builder.main(["--write", str(target)]) == 0
    assert target.read_text(encoding="utf-8") == render_page()
