# Copyright © 2025, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

import logging
import os

from dotenv import load_dotenv
from fastmcp.server.auth.providers.jwt import JWTVerifier

from .auth import PermissiveOAuthProxy
from .env import env_bool, parse_log_results
from .exceptions import ConfigError
from .ssl_patch import disable_tls_verification

load_dotenv()

SSL_VERIFY = env_bool("SSL_VERIFY", True)
ALLOW_RAW_BEARER = env_bool("ALLOW_RAW_BEARER", False)
# Issue and enforce client secrets for MCP clients that register asking for
# one (default: false). FastMCP 4 registers every client as public; Microsoft
# 365 Copilot's registration service asks for client_secret_basic and refuses
# a registration that comes back without a secret, so a deployment used from a
# Copilot declarative agent needs this on. Clients that register as public are
# unaffected. See sas_mcp_server.auth.PermissiveOAuthProxy.register_client.
MCP_OAUTH_CLIENT_SECRETS = env_bool("MCP_OAUTH_CLIENT_SECRETS", False)
AUTH_ENABLED = env_bool("VIYA_AUTH", True)
# Posit Connect mode (HTTP only, default: false). Connect signs MCP clients in
# itself (its own OAuth server, or a Connect API key), so the server's SAS
# Logon OAuth proxy is switched off and never reached. Instead, each tool call
# trades the per-request user session token Connect forwards for that user's
# SAS Viya access token, through a Connect viewer OAuth integration whose
# provider is SAS Logon. See sas_mcp_server.posit_connect and
# deploy/POSIT-CONNECT.md.
POSIT_CONNECT_OAUTH = env_bool("POSIT_CONNECT_OAUTH", False)
# GUID of the SAS Logon integration, sent as the exchange's audience. Only
# needed when the content has more than one OAuth integration attached.
POSIT_CONNECT_INTEGRATION_GUID = os.getenv("POSIT_CONNECT_INTEGRATION_GUID", "").strip() or None

# --- Opt-in collection mode (telemetry) -------------------------------------
# Master switch. Default OFF; must be explicitly true/1/yes/on. When false,
# install_telemetry() returns immediately: no middleware, no schema change,
# zero overhead.
COLLECTION_MODE = env_bool("COLLECTION_MODE", False)
# DOTTED default matches the existing credentials dir ~/.sas-mcp-server/ (see
# .env.sample note re: the user-stated dot-less path) and sits outside the tree
# mcp.http_app() serves. Expanded with os.path.expanduser at install time.
COLLECTION_LOG_PATH = os.getenv(
    "COLLECTION_LOG_PATH", "~/.sas-mcp-server/tool-usage.log"
)
# Per-field cap (bytes) for arguments/goal/error. Raised from 4 KiB so the
# submitted SAS code / queries — the core signal — are actually captured.
COLLECTION_MAX_FIELD_BYTES = int(os.getenv("COLLECTION_MAX_FIELD_BYTES", "16384"))
# Separate (smaller) cap for tool RESULTS. Results tend to be large and less
# central to the analysis than the arguments, so they get a tighter bound.
COLLECTION_MAX_RESULT_BYTES = int(os.getenv("COLLECTION_MAX_RESULT_BYTES", "8192"))
# RotatingFileHandler rollover size (bytes); default 10 MiB.
COLLECTION_MAX_LOG_BYTES = int(
    os.getenv("COLLECTION_MAX_LOG_BYTES", str(10 * 1024 * 1024))
)
# RotatingFileHandler backupCount; rotated files glob as tool-usage.log*.
COLLECTION_LOG_BACKUPS = int(os.getenv("COLLECTION_LOG_BACKUPS", "3"))
# Whether 'goal' is appended to each schema's required[]. Escape hatch = false.
COLLECTION_REQUIRE_GOAL = env_bool("COLLECTION_REQUIRE_GOAL", True)
# Privacy dial for tool RESULTS — tri-state:
#   never    — results recorded as a content-free shape summary
#            ({"_type":"object","_keys":[...names]}), NOT their contents, so
#            data-sensitive shops contribute usage signal without exfiltrating
#            table rows or SAS listings. Note this makes a success and a
#            tool-declared failure indistinguishable in the log.
#   failures (DEFAULT) — full (capped + redacted) result contents ONLY when the call
#            errored at the MCP layer or the tool itself declared a failure
#            (status apply_failed / invalid_* / not_found / ...). Successes
#            stay shape-only. The middle ground: failure diagnostics are the
#            highest-value trace data and rarely carry table rows.
#   always   — full (capped + redacted) result contents on every call.
# Back-compat: true/1/yes/on -> always; false/0/no/off -> never.
# Parsing lives in env.py alongside env_bool, which owns the boolean spellings.
COLLECTION_LOG_RESULTS = parse_log_results(os.getenv("COLLECTION_LOG_RESULTS"))
# Free-text experiment label stamped into each run_start record — tag A/B runs
# (skill on/off, server build) so traces are self-describing.
COLLECTION_RUN_TAG = os.getenv("COLLECTION_RUN_TAG", "") or None
# Accept the former name so an existing .env keeps labelling its runs. Dropping
# it silently would only surface AFTER an A/B arm finished, as an untagged
# header — i.e. the arm has to be re-run. Warn like parse_log_results does.
_legacy_tag = os.getenv("COLLECTION_SESSION_TAG", "") or None
if _legacy_tag and not COLLECTION_RUN_TAG:
    logging.getLogger(__name__).warning(
        "COLLECTION_SESSION_TAG is deprecated; using it as COLLECTION_RUN_TAG. "
        "Rename it — telemetry groups by run, not by MCP session."
    )
    COLLECTION_RUN_TAG = _legacy_tag

# --- Opt-in HTTP debug trace ------------------------------------------------
# Master switch. Default OFF. When true, every request sent to SAS Viya through
# viya_client.make_client — and its response — is appended to a SEPARATE JSONL
# file (never the server log: under stdio, stdout is the protocol stream).
# Credential-shaped headers/params/keys and Bearer/JWT strings are redacted;
# PII in data values is not. Wiring lives in sas_mcp_server.http_debug.
HTTP_DEBUG = env_bool("HTTP_DEBUG", False)
# Trace-file path. Same dotted directory as the collection log and credentials,
# outside the tree the HTTP server serves. Expanded at install time.
HTTP_DEBUG_LOG_PATH = os.getenv(
    "HTTP_DEBUG_LOG_PATH", "~/.sas-mcp-server/http-debug.log"
)
# Cap (bytes) on each recorded request/response body; 0 records no bodies,
# only method, URL, headers, status and timing.
HTTP_DEBUG_MAX_BODY_BYTES = int(os.getenv("HTTP_DEBUG_MAX_BODY_BYTES", "4096"))
# RotatingFileHandler rollover size (default 10 MiB) and backups kept, as for
# the collection log.
HTTP_DEBUG_MAX_LOG_BYTES = int(
    os.getenv("HTTP_DEBUG_MAX_LOG_BYTES", str(10 * 1024 * 1024))
)
HTTP_DEBUG_LOG_BACKUPS = int(os.getenv("HTTP_DEBUG_LOG_BACKUPS", "3"))

_logger = logging.getLogger(__name__)

if not SSL_VERIFY:
    # Self-signed Viya certificates. Patches httpx AND httpx2 (FastMCP 4's
    # client), so the exemption keeps covering FastMCP's own JWKS/OAuth calls
    # across a major upgrade. See sas_mcp_server.ssl_patch.
    disable_tls_verification()

VIYA_ENDPOINT = os.getenv("VIYA_ENDPOINT", "").rstrip("/")
CLIENT_ID = os.getenv("CLIENT_ID", "sas-mcp")
HOST_PORT = int(os.getenv("HOST_PORT", "8134"))
MCP_SIGNING_KEY = os.getenv("MCP_SIGNING_KEY", "default")
CONTEXT_NAME = os.getenv("COMPUTE_CONTEXT_NAME", "SAS Job Execution compute context")
# Name advertised to MCP clients as serverInfo.name during the initialize
# handshake. Clients label the server with this rather than the key in their own
# config, so one server per Viya environment can be told apart.
DEFAULT_SERVER_NAME = "SAS Viya Execution MCP Server"
SERVER_NAME = os.getenv("MCP_SERVER_NAME", DEFAULT_SERVER_NAME)
COMPUTE_SESSION_ID = os.getenv("COMPUTE_SESSION_ID", "").strip()
# The SAS Viya host this server is meant to reach (default: unset, no check).
# A launcher that starts one server per environment sets it from the same
# source that chose the environment, e.g. ``hc-build.example.com``. When it
# does not match VIYA_ENDPOINT's host, every tool that is not read-only refuses
# with a structured error and read tools keep working, so the mismatch can be
# diagnosed but nothing is written to the wrong deployment. A port is compared
# only when the value names one. See sas_mcp_server.tools._access.
MCP_EXPECT_HOST = os.getenv("MCP_EXPECT_HOST", "").strip()
# Name of the environment profile that started this server (default: unset).
# Reported by the server_status tool, nothing else reads it.
MCP_PROFILE = os.getenv("MCP_PROFILE", "").strip()
# Optional tool-tier selection, e.g. "0-4" or "0,1,7". Empty means all tiers.
# Parsed by sas_mcp_server.tools.resolve_enabled_tiers.
MCP_TIERS = os.getenv("MCP_TIERS", "")
# Read-only mode: register only tools that neither change server-side state nor
# cause server-side work. Composes with (does not replace) MCP_TIERS — the split
# cuts across tiers, so this filters whichever tiers are enabled. Default OFF.
# Classification lives in sas_mcp_server.tools._access.READ_ONLY_TOOLS.
MCP_READ_ONLY = env_bool("MCP_READ_ONLY", False)
# Browser landing page on the MCP endpoint (HTTP mode). A plain browser GET of
# /mcp (Accept: text/html) gets an explanatory page with the tool catalogue and
# client-config snippets instead of FastMCP's bare 401. Unauthenticated by
# design and shows only deployment shape (name, version, Viya host, tiers,
# tool names + one-line summaries) — set false to hide it and get the 401 back.
# Rendering lives in sas_mcp_server.landing.
MCP_LANDING_PAGE = env_bool("MCP_LANDING_PAGE", True)
# Interactive views (MCP Apps, default: true). Tools whose results read badly
# as text — data grids, SAS logs, glossary forms — also carry a small HTML view
# that hosts supporting the MCP Apps extension (Claude, ChatGPT, M365 Copilot,
# VS Code, Cursor) render beside the result. Purely additive: the tool's return
# value is unchanged, and a host without the extension sees nothing different.
# Set false to register no views. The views live in sas_mcp_server.ui.
MCP_APPS = env_bool("MCP_APPS", True)
# Stateless HTTP (default: false). The 2026-07-28 protocol revision has no
# session: each request carries its own protocol version and capabilities, and
# the handshake is ``server/discover``. FastMCP's default (stateful) transport
# refuses that request with "Missing session ID", so a client that speaks only
# the new revision — claude.ai's connector backend does — cannot talk to the
# server. Set true to serve every request without a session; the legacy
# ``initialize`` handshake keeps working either way. Costs a fresh transport per
# request, which is why it is not the default.
MCP_STATELESS_HTTP = env_bool("MCP_STATELESS_HTTP", False)
# Email draft in the decision scoring view (default: off). The result card can
# offer a "Draft email" button that opens a draft of the result for the person
# to address and send themselves; nothing is ever sent by the server or the
# view. "outlook" opens an Outlook on the web draft (with a link to the default
# mail app as well), "mail" opens the default mail app (a mailto: link), "off"
# shows no email controls, only Copy summary.
EMAIL_DRAFT_CHOICES = ("off", "outlook", "mail")
MCP_EMAIL_DRAFT = os.getenv("MCP_EMAIL_DRAFT", "").strip().lower() or "off"
if MCP_EMAIL_DRAFT not in EMAIL_DRAFT_CHOICES:
    raise ConfigError(
        f"MCP_EMAIL_DRAFT must be one of {', '.join(EMAIL_DRAFT_CHOICES)}, got {MCP_EMAIL_DRAFT!r}."
    )
# Default SAS Content folder for the assets the tools create (default: none).
# Rule sets and decision flows are always stored in a folder: the one a call
# names, else this one. With neither, the tool refuses and tells the model to
# ask the user for a folder. Accepts a folder URI (/folders/folders/<id>, or
# /folders/folders/@myFolder for each person's own My Folder), a folder ID, or
# a path such as /Public/Content/Decisions. Resolved per call, with the
# caller's own permissions. See sas_mcp_server.helpers.folder_helpers.
MCP_DEFAULT_FOLDER = os.getenv("MCP_DEFAULT_FOLDER", "").strip()
# Where the model tools publish when a call names no destination (default:
# maslocal, the Micro Analytic Score destination every Viya has). Used by
# publish_model, publish_ml_champion_model and publish_decision_flow.
# list_publishing_destinations shows the names a deployment has.
MCP_DEFAULT_PUBLISH_DESTINATION = os.getenv("MCP_DEFAULT_PUBLISH_DESTINATION", "").strip() or "maslocal"
# The SAS Model Manager repository that new projects and registered models go
# into when a call names none (default: Public). Projects live under
# /Model Repositories/<repository>, never in SAS Content, so MCP_DEFAULT_FOLDER
# does not apply to them. list_model_repositories shows the names.
MCP_DEFAULT_MODEL_REPOSITORY = os.getenv("MCP_DEFAULT_MODEL_REPOSITORY", "").strip() or "Public"
# Rename tools on the wire (default: empty, no renaming). Comma-separated
# ``old=new`` pairs, each replacing a tool-name prefix: ``catalog_=infocat_``
# presents catalog_search as infocat_search, and so on. For hosts that refuse
# names the protocol allows — Microsoft Copilot Studio's agent runtime fails
# every turn (MCS-2011) while a tool starting with ``catalog_`` is listed.
# Only what the client sees changes; the original names stay callable.
# Parsed and applied by sas_mcp_server.tool_rename.
MCP_TOOL_RENAME = os.getenv("MCP_TOOL_RENAME", "")

_mcp_base_url = os.getenv("MCP_BASE_URL", "").strip()
# An empty value is the documented .env.sample default. Also ignore values
# that are plainly placeholder comments instead of URLs.
MCP_BASE_URL = _mcp_base_url if _mcp_base_url and not _mcp_base_url.startswith("#") else f"http://localhost:{HOST_PORT}"

# Upper bound on binary export bytes returned inline as an embedded resource by
# ``export_report``. Larger exports are refused with guidance rather than
# streamed through the model context (default 25 MiB).
MAX_EXPORT_INLINE_BYTES = int(os.getenv("MAX_EXPORT_INLINE_BYTES", str(25 * 1024 * 1024)))

# Upper bound on bytes accepted from the server-side upload sources
# (``upload_data`` / ``upload_file`` with ``file_path`` or ``url``). The whole
# source is buffered in memory while it is re-posted to Viya, so without a cap
# one oversized URL fetch can OOM-kill the process. Default 100 MiB — SAS
# Viya's own default file-upload limit — because a bigger payload would be
# refused upstream anyway; if your Viya administrator raises the Viya-side
# limit, raise this with it (and revisit the pod memory limit, see
# deploy/SCALING.md).
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(100 * 1024 * 1024)))

# --- Catalog privacy gate (default: off) ------------------------------------
# Checks the data a tool call would read against SAS Data Governance before the
# call runs: the privacy tag of every column, whether the table has been
# analysed, and whether a steward approved it. Off unless MCP_GOVERNANCE_PRIVACY
# names at least one tag; then, and only then, the middleware is installed and
# the catalog is ever contacted. The policy lives in
# sas_mcp_server.governance; every value is checked here, at startup.


def _choice(name: str, raw: str | None, choices: tuple[str, ...], default: str) -> str:
    value = (raw or "").strip().lower() or default
    if value not in choices:
        raise ConfigError(f"{name} must be one of {', '.join(choices)}, got {value!r}.")
    return value


def _whole_number(name: str, given: str | None, default: int) -> int:
    raw = (given or "").strip() or str(default)
    try:
        number = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}.") from None
    if number < 0:
        raise ConfigError(f"{name} can't be negative, got {raw!r}.")
    return number


GOVERNANCE_TAGS = ("private", "sensitive", "candidate")
_raw_privacy = [t.strip().lower() for t in os.getenv("MCP_GOVERNANCE_PRIVACY", "").split(",") if t.strip()]
_bad_privacy = sorted(set(_raw_privacy) - set(GOVERNANCE_TAGS))
if _bad_privacy:
    raise ConfigError(
        f"MCP_GOVERNANCE_PRIVACY takes any of {', '.join(GOVERNANCE_TAGS)}, got {', '.join(_bad_privacy)}."
    )
# The selected tags in a fixed order, comma-separated; empty means off.
MCP_GOVERNANCE_PRIVACY = ",".join(t for t in GOVERNANCE_TAGS if t in _raw_privacy)
_GOV_MODES = ("enforce", "audit")
_GOV_FLAGGED = ("block", "approved", "note")
_GOV_VALIDITY = ("structure", "analysis", "always")
_GOV_UNANALYZED = ("block", "analyze", "note")
MCP_GOVERNANCE_MODE = _choice("MCP_GOVERNANCE_MODE", os.getenv("MCP_GOVERNANCE_MODE"), _GOV_MODES, "enforce")
MCP_GOVERNANCE_ON_FLAGGED = _choice(
    "MCP_GOVERNANCE_ON_FLAGGED", os.getenv("MCP_GOVERNANCE_ON_FLAGGED"), _GOV_FLAGGED, "block"
)
# Review statuses that count as approved, comma-separated; every other status
# (review, flagged, warning, none, or one a later release adds) does not.
MCP_GOVERNANCE_APPROVED_STATUS = ",".join(dict.fromkeys(
    s.strip().lower() for s in os.getenv("MCP_GOVERNANCE_APPROVED_STATUS", "").split(",") if s.strip()
)) or "approved"
MCP_GOVERNANCE_APPROVAL_VALID = _choice(
    "MCP_GOVERNANCE_APPROVAL_VALID", os.getenv("MCP_GOVERNANCE_APPROVAL_VALID"), _GOV_VALIDITY, "structure"
)
MCP_GOVERNANCE_APPROVAL_MAX_AGE_DAYS = _whole_number(
    "MCP_GOVERNANCE_APPROVAL_MAX_AGE_DAYS", os.getenv("MCP_GOVERNANCE_APPROVAL_MAX_AGE_DAYS"), 0
)
MCP_GOVERNANCE_ON_UNANALYZED = _choice(
    "MCP_GOVERNANCE_ON_UNANALYZED", os.getenv("MCP_GOVERNANCE_ON_UNANALYZED"), _GOV_UNANALYZED, "block"
)
MCP_GOVERNANCE_ANALYZE_LIMIT = _whole_number(
    "MCP_GOVERNANCE_ANALYZE_LIMIT", os.getenv("MCP_GOVERNANCE_ANALYZE_LIMIT"), 20
)
MCP_GOVERNANCE_ON_UNKNOWN = _choice(
    "MCP_GOVERNANCE_ON_UNKNOWN", os.getenv("MCP_GOVERNANCE_ON_UNKNOWN"), ("block", "note"), "block"
)
MCP_GOVERNANCE_ON_ERROR = _choice(
    "MCP_GOVERNANCE_ON_ERROR", os.getenv("MCP_GOVERNANCE_ON_ERROR"), ("block", "allow"), "block"
)
MCP_GOVERNANCE_CACHE_SECONDS = _whole_number(
    "MCP_GOVERNANCE_CACHE_SECONDS", os.getenv("MCP_GOVERNANCE_CACHE_SECONDS"), 300
)

# Timeout in seconds for every SAS Viya REST call the tools make (connect, read,
# write and pool wait alike). The default is generous because some calls are
# slow by nature: a compute session spinning up, a long job log, a large table
# page. Lower it to fail fast behind a proxy that drops idle connections; raise
# it for a deployment whose compute contexts take longer to start.
_raw_timeout = os.getenv("VIYA_CLIENT_TIMEOUT", "300").strip() or "300"
try:
    VIYA_CLIENT_TIMEOUT = float(_raw_timeout)
except ValueError:
    raise ConfigError(
        f"VIYA_CLIENT_TIMEOUT must be a number of seconds, got {_raw_timeout!r}."
    ) from None
if not VIYA_CLIENT_TIMEOUT > 0:
    raise ConfigError(
        f"VIYA_CLIENT_TIMEOUT must be greater than 0 seconds, got {_raw_timeout!r}."
    )

if not VIYA_ENDPOINT:
    raise ConfigError(
        "VIYA_ENDPOINT is not set. Please set it in the environment variables."
    )

if POSIT_CONNECT_OAUTH and not AUTH_ENABLED:
    raise ConfigError(
        "POSIT_CONNECT_OAUTH=true needs VIYA_AUTH left on: Connect mode sends each "
        "user's own SAS Viya token, which VIYA_AUTH=false would drop."
    )
if POSIT_CONNECT_OAUTH and ALLOW_RAW_BEARER:
    raise ConfigError(
        "ALLOW_RAW_BEARER cannot be combined with POSIT_CONNECT_OAUTH: on Posit Connect "
        "the Authorization header carries the Connect credential, not a Viya token."
    )

AUTHORIZATION_ENDPOINT = f"{VIYA_ENDPOINT}/SASLogon/oauth/authorize"
TOKEN_ENDPOINT = f"{VIYA_ENDPOINT}/SASLogon/oauth/token"
JWKS_URI = f"{VIYA_ENDPOINT}/SASLogon/token_keys"


token_verifier = JWTVerifier(jwks_uri=JWKS_URI, audience=[])

# The server's own SAS Logon sign-in. Not built in Posit Connect mode: Connect
# handles sign-in, and building the proxy creates its client-storage directory
# under FastMCP's home at import, which a Connect sandbox need not allow.
viya_auth: PermissiveOAuthProxy | None = None if POSIT_CONNECT_OAUTH else PermissiveOAuthProxy(
    upstream_authorization_endpoint=AUTHORIZATION_ENDPOINT,
    upstream_token_endpoint=TOKEN_ENDPOINT,
    upstream_client_id=CLIENT_ID,
    upstream_client_secret=None,
    # Keep in step with upstream_client_secret above: sas-mcp is registered as a
    # public client (allowpublic, no secret — see examples/register_mcp_client.py),
    # so the token exchange must present no password at all. Say so explicitly
    # rather than leave it inferred. FastMCP 4.0 replaced authlib's OAuth2 client
    # with its own, and the replacement defaults to client_secret_basic whether or
    # not a secret exists, where authlib chose "none" when there was none. The
    # None above was f-string interpolated into Basic base64("sas-mcp:None") and
    # SAS Logon rejected every browser sign-in with "invalid_client: Missing
    # credentials" (#54). If a client secret ever becomes configurable, this has
    # to become conditional on it.
    token_endpoint_auth_method="none",
    jwt_signing_key=MCP_SIGNING_KEY,
    base_url=MCP_BASE_URL,
    # An MCP client opens a fresh loopback port for every sign-in. FastMCP 4.0
    # turns CIMD on by default, and a client whose client_id is an HTTPS URL
    # (GitHub Copilot CLI is one) then has its callback checked against the
    # redirect URIs in its own published metadata document — which lists fixed
    # ports and gets no loopback exemption, so the check can never pass. It
    # cannot be widened from here either: the document check runs first, and
    # allowed_client_redirect_uris only narrows what the document already
    # permits. Off, those client IDs take the ordinary dynamic-registration
    # path, which does let loopback ports vary (RFC 8252 §7.3) and is what every
    # other MCP client already uses. The trade is that this server no longer
    # advertises client_id_metadata_document_supported or private_key_jwt —
    # correct, since with CIMD off it supports neither (#58). The underlying
    # asymmetry is FastMCP's: its DCR path implements the loopback rule and its
    # CIMD path does not; drop this line if that is ever reconciled.
    enable_cimd=False,
    forward_pkce=True,
    token_verifier=token_verifier,
    valid_scopes=["openid"],
    allow_raw_bearer=ALLOW_RAW_BEARER,
    client_secrets=MCP_OAUTH_CLIENT_SECRETS,
)
