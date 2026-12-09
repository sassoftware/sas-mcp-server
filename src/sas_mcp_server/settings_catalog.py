# Copyright © 2025, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""Every environment setting the server reads, described once.

The configuration builder (:mod:`sas_mcp_server.config_builder`) renders its
form and its ``.env``, Helm values and client config from this list. The tests
in ``tests/test_settings_catalog.py`` keep the list honest: every variable the
code reads must be here, every key in ``.env.sample`` must be here, defaults
must match what :mod:`sas_mcp_server.config` falls back to, and every Helm
value named here must exist in the chart.

Like :mod:`sas_mcp_server.env`, this module imports nothing from the server
configuration, so the builder can render without ``VIYA_ENDPOINT`` being set.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

HTTP = "http"
STDIO = "stdio"
BOTH = (HTTP, STDIO)


@dataclass(frozen=True)
class Setting:
    """One environment variable, as the builder presents it.

    Attributes:
        name: The variable's name.
        group: The form section it appears in.
        kind: How it is edited: ``text``, ``url``, ``path``, ``secret``, ``bool``,
            ``int``, ``number``, ``choice`` or ``tiers``.
        default: The value the server uses when the variable is unset, written
            as it would appear in a ``.env`` file.
        help: One or two plain sentences for the form.
        modes: The transports it applies to (``http``, ``stdio`` or both).
        choices: The allowed values of a ``choice`` setting.
        helm: Its key in the Helm chart's ``values.yaml``, dotted, or ``""`` when
            the chart passes it through ``extraEnv``.
        requires: Another boolean setting this one only matters with.
        advanced: Hidden until the form shows advanced settings.
        required: The server refuses to start without it.
        http_default: The value the builder starts from for a shared (HTTP)
            server, when that should be stricter than the server's own default.
            It matches the Helm chart's default, which the tests check.
    """

    name: str
    group: str
    kind: str
    default: str
    help: str
    modes: tuple[str, ...] = BOTH
    choices: tuple[str, ...] = ()
    helm: str = ""
    requires: str = ""
    advanced: bool = False
    required: bool = False
    http_default: str = ""


G_VIYA = "Connect to SAS Viya"
G_HTTP = "HTTP server"
G_TOOLS = "Tools"
G_VIEWS = "Interactive views"
G_DEFAULTS = "Where the tools put what they create"
G_COMPUTE = "Compute"
G_LIMITS = "Limits"
G_STDIO = "Signing in (stdio)"
G_DEBUG = "HTTP debug trace"
G_COLLECT = "Usage collection"
G_GOVERN = "Privacy gate (SAS Data Governance)"

GROUPS: tuple[str, ...] = (
    G_VIYA, G_HTTP, G_TOOLS, G_GOVERN, G_VIEWS, G_DEFAULTS, G_COMPUTE, G_LIMITS, G_STDIO, G_DEBUG, G_COLLECT,
)

SETTINGS: tuple[Setting, ...] = (
    # --- Connect to SAS Viya ---------------------------------------------------
    Setting("VIYA_ENDPOINT", G_VIYA, "url", "",
            "The SAS Viya address, such as https://viya.example.com.",
            helm="viya.endpoint", required=True),
    Setting("SSL_VERIFY", G_VIYA, "bool", "true",
            "Check the Viya server's TLS certificate. Turn off only for a self-signed certificate.",
            helm="viya.sslVerify"),
    Setting("VIYA_CLIENT_TIMEOUT", G_VIYA, "number", "300",
            "Seconds to wait for each Viya REST call. Compute sessions can take a while to start.",
            helm="server.clientTimeout"),
    Setting("CLIENT_ID", G_VIYA, "text", "sas-mcp",
            "The OAuth client registered in SAS Logon for this server (see examples/register_mcp_client.py).",
            helm="viya.clientId"),
    Setting("VIYA_AUTH", G_VIYA, "bool", "true",
            "Sign users in through SAS Logon. Turn off only for a Viya that needs no authentication.",
            helm="server.authEnabled", advanced=True),
    # --- HTTP server ---------------------------------------------------------------
    Setting("HOST_PORT", G_HTTP, "int", "8134",
            "The port the server listens on.", modes=(HTTP,), helm="server.port"),
    Setting("MCP_BASE_URL", G_HTTP, "url", "",
            "The address clients use to reach this server, such as https://sas-mcp.example.com. "
            "Empty means http://localhost:<port>, which only works on this machine.",
            modes=(HTTP,), helm="ingress.baseUrlOverride"),
    Setting("MCP_SIGNING_KEY", G_HTTP, "secret", "default",
            "The key that signs the tokens this server issues. Use a long random value for any shared deployment.",
            modes=(HTTP,), helm="signingKey.value"),
    Setting("MCP_STATELESS_HTTP", G_HTTP, "bool", "false",
            "Serve requests without an MCP session. Needed for Claude custom connectors and "
            "Microsoft 365 Copilot, which speak only the sessionless protocol.",
            modes=(HTTP,), helm="server.statelessHttp"),
    Setting("MCP_OAUTH_CLIENT_SECRETS", G_HTTP, "bool", "false",
            "Give a client secret to clients that register asking for one. Needed for a Microsoft 365 "
            "Copilot declarative agent.",
            modes=(HTTP,), helm="server.oauthClientSecrets"),
    Setting("MCP_LANDING_PAGE", G_HTTP, "bool", "true",
            "Show an explanatory page, and this builder, to a browser that opens the MCP address.",
            modes=(HTTP,), helm="server.landingPage"),
    Setting("ALLOW_RAW_BEARER", G_HTTP, "bool", "false",
            "Also accept a Viya access token sent directly, for automation that already holds one. "
            "Any token this Viya signed is then accepted.",
            modes=(HTTP,), helm="server.allowRawBearer", advanced=True),
    Setting("POSIT_CONNECT_OAUTH", G_HTTP, "bool", "false",
            "Run as content on Posit Connect. Connect signs clients in, and each user's SAS Viya token "
            "comes from a Connect OAuth integration for SAS Logon. See deploy/POSIT-CONNECT.md.",
            modes=(HTTP,), advanced=True),
    Setting("POSIT_CONNECT_INTEGRATION_GUID", G_HTTP, "text", "",
            "The SAS Logon integration to use when the content has more than one OAuth integration.",
            modes=(HTTP,), requires="POSIT_CONNECT_OAUTH", advanced=True),
    Setting("POSIT_CONNECT_API_URL", G_HTTP, "url", "",
            "Where the server reaches Connect's API. Empty uses the CONNECT_SERVER Connect sets; set it for "
            "off-host execution, where that address is the content's own pod.",
            modes=(HTTP,), requires="POSIT_CONNECT_OAUTH", advanced=True),
    # --- Tools -------------------------------------------------------------------------
    Setting("MCP_TIERS", G_TOOLS, "tiers", "",
            "Which groups of tools to offer. Empty offers all of them.", helm="server.tiers"),
    Setting("MCP_READ_ONLY", G_TOOLS, "bool", "false",
            "Offer only the tools that neither change anything nor start work in Viya.",
            helm="server.readOnly"),
    Setting("MCP_EXPECT_HOST", G_TOOLS, "text", "",
            "The SAS Viya host this server should reach, such as viya.example.com. When VIYA_ENDPOINT points "
            "elsewhere, tools that write or run code refuse and read tools keep working. Set it from a different "
            "source than VIYA_ENDPOINT.",
            advanced=True),
    Setting("MCP_PROFILE", G_TOOLS, "text", "",
            "Name of the environment profile that started the server. Only server_status reports it.",
            advanced=True),
    Setting("MCP_SERVER_NAME", G_TOOLS, "text", "SAS Viya Execution MCP Server",
            "The name clients show for this server. Give each deployment its own.", helm="server.name"),
    Setting("ALLOW_LOCAL_FILE_UPLOAD", G_TOOLS, "bool", "true",
            "Let upload_data and upload_file read a file from the server's own disk. "
            "On a shared server, that disk is the server's, not the user's.",
            helm="server.allowLocalFileUpload", advanced=True, http_default="false"),
    Setting("MCP_TOOL_RENAME", G_TOOLS, "text", "",
            "Rename tools for hosts that refuse some names, as old=new prefix pairs. "
            "Copilot Studio needs catalog_=infocat_.",
            helm="server.toolRename", advanced=True),
    # --- Privacy gate -----------------------------------------------------------------
    Setting("MCP_GOVERNANCE_PRIVACY", G_GOVERN, "text", "",
            "Privacy tags that gate data: any of private, sensitive and candidate, comma-separated. Before a "
            "tool reads a table, the server checks its columns' tags in SAS Data Governance. Empty turns the "
            "gate off, and the catalog is never contacted."),
    Setting("MCP_GOVERNANCE_MODE", G_GOVERN, "choice", "enforce",
            "Enforce the decisions, or only log them (audit) while every call runs.",
            choices=("enforce", "audit")),
    Setting("MCP_GOVERNANCE_ON_FLAGGED", G_GOVERN, "choice", "block",
            "What a tagged column does to a call: refuse it, allow it when a steward approved the table "
            "(approved), or run it with a note.",
            choices=("block", "approved", "note")),
    Setting("MCP_GOVERNANCE_APPROVAL_VALID", G_GOVERN, "choice", "structure",
            "When an approval stops counting: when a column gets a tag after it, by analysis or by a steward "
            "setting its type by hand (structure), after any new analysis (analysis), or never (always).",
            choices=("structure", "analysis", "always"), advanced=True),
    Setting("MCP_GOVERNANCE_APPROVED_STATUS", G_GOVERN, "text", "approved",
            "Review statuses that count as approved, comma-separated. Every other status (review, flagged, "
            "warning, none) does not.", advanced=True),
    Setting("MCP_GOVERNANCE_APPROVAL_MAX_AGE_DAYS", G_GOVERN, "int", "0",
            "Days an approval counts before a steward must approve again. 0 means no limit.", advanced=True),
    Setting("MCP_GOVERNANCE_ON_UNANALYZED", G_GOVERN, "choice", "block",
            "What a table the catalog hasn't analysed does to a call: refuse it, refuse it and start the "
            "catalog's analysis (analyze), or run it with a note.",
            choices=("block", "analyze", "note")),
    Setting("MCP_GOVERNANCE_ANALYZE_LIMIT", G_GOVERN, "int", "20",
            "Analyses the gate may start per hour, at most one per table.", advanced=True),
    Setting("MCP_GOVERNANCE_ON_UNKNOWN", G_GOVERN, "choice", "block",
            "What data the gate can't identify does to a call: SAS code, job logs, files and exported reports "
            "for now. Refuse it, or run it with a note.",
            choices=("block", "note")),
    Setting("MCP_GOVERNANCE_ON_ERROR", G_GOVERN, "choice", "block",
            "What happens while the catalog can't be reached: refuse, or allow with a note.",
            choices=("block", "allow"), advanced=True),
    Setting("MCP_GOVERNANCE_CACHE_SECONDS", G_GOVERN, "int", "300",
            "Seconds a user's catalog lookup of a table is reused, and so how long a new tag or approval "
            "takes to reach the gate. 0 asks the catalog on every call.",
            advanced=True),
    # --- Interactive views --------------------------------------------------------
    Setting("MCP_APPS", G_VIEWS, "bool", "true",
            "Add interactive views (data grids, SAS logs, forms) for clients that show them.",
            helm="server.apps"),
    Setting("MCP_EMAIL_DRAFT", G_VIEWS, "choice", "off",
            "Offer a Draft email button on the decision scoring card. The user addresses and sends "
            "the draft; nothing is sent by the server.",
            choices=("off", "outlook", "mail"), helm="server.emailDraft", requires="MCP_APPS"),
    # --- Defaults ---------------------------------------------------------------------
    Setting("MCP_DEFAULT_FOLDER", G_DEFAULTS, "text", "",
            "SAS Content folder for new rule sets and decision flows when a call names none: a path, "
            "folder URI or ID. /folders/folders/@myFolder means each user's My Folder. Empty means "
            "the assistant asks.",
            helm="server.defaultFolder"),
    Setting("MCP_DEFAULT_PUBLISH_DESTINATION", G_DEFAULTS, "text", "maslocal",
            "Where models and decisions are published when a call names no destination.",
            helm="server.defaultPublishDestination"),
    Setting("MCP_DEFAULT_MODEL_REPOSITORY", G_DEFAULTS, "text", "Public",
            "The SAS Model Manager repository for new projects and registered models.",
            helm="server.defaultModelRepository"),
    # --- Compute ------------------------------------------------------------------------
    Setting("COMPUTE_CONTEXT_NAME", G_COMPUTE, "text", "SAS Job Execution compute context",
            "The compute context SAS code runs in.", helm="viya.computeContextName"),
    Setting("COMPUTE_SESSION_ID", G_COMPUTE, "text", "",
            "Reuse one fixed compute session, for a Viya without compute contexts.",
            helm="viya.computeSessionId", advanced=True),
    # --- Limits --------------------------------------------------------------------------
    Setting("MAX_UPLOAD_BYTES", G_LIMITS, "int", "104857600",
            "Largest file the server fetches to upload, in bytes. 100 MiB matches Viya's own default limit.",
            advanced=True),
    Setting("MAX_EXPORT_INLINE_BYTES", G_LIMITS, "int", "26214400",
            "Largest report export returned in a result, in bytes.", advanced=True),
    # --- stdio sign-in ----------------------------------------------------------------
    Setting("SAS_CLI_CONFIG", G_STDIO, "path", "",
            "The folder that holds .sas/credentials.json from sas-viya auth loginCode. Empty means your home folder.",
            modes=(STDIO,)),
    Setting("SAS_CLI_CLIENT_ID", G_STDIO, "text", "sas.cli",
            "The OAuth client that refreshes tokens from the SAS Viya CLI's cache.",
            modes=(STDIO,), advanced=True),
    Setting("AUTH_HELPER_CLIENT_ID", G_STDIO, "text", "vscode",
            "The OAuth client sas-mcp-login signs in with and refreshes its tokens with.",
            modes=(STDIO,), advanced=True),
    # --- HTTP debug trace ----------------------------------------------------------
    Setting("HTTP_DEBUG", G_DEBUG, "bool", "false",
            "Write every Viya request and response to a separate file. Credentials are redacted; "
            "data in bodies is not.", advanced=True),
    Setting("HTTP_DEBUG_LOG_PATH", G_DEBUG, "path", "~/.sas-mcp-server/http-debug.log",
            "Where the trace is written.", requires="HTTP_DEBUG", advanced=True),
    Setting("HTTP_DEBUG_MAX_BODY_BYTES", G_DEBUG, "int", "4096",
            "Bytes of each body to record. 0 records no bodies.", requires="HTTP_DEBUG", advanced=True),
    Setting("HTTP_DEBUG_MAX_LOG_BYTES", G_DEBUG, "int", "10485760",
            "Size of a trace file before it rolls over.", requires="HTTP_DEBUG", advanced=True),
    Setting("HTTP_DEBUG_LOG_BACKUPS", G_DEBUG, "int", "3",
            "Rolled-over trace files to keep.", requires="HTTP_DEBUG", advanced=True),
    # --- Usage collection -------------------------------------------------------------
    Setting("COLLECTION_MODE", G_COLLECT, "bool", "false",
            "Record every tool call, with its arguments and the assistant's stated goal, to a local "
            "file you can share with the maintainers. Read .env.sample before turning it on.",
            helm="telemetry.enabled", advanced=True),
    Setting("COLLECTION_LOG_PATH", G_COLLECT, "path", "~/.sas-mcp-server/tool-usage.log",
            "Where the log is written.", helm="telemetry.logPath", requires="COLLECTION_MODE", advanced=True),
    Setting("COLLECTION_LOG_RESULTS", G_COLLECT, "choice", "failures",
            "Which tool results to record in full: never, only failed calls, or always.",
            choices=("never", "failures", "always"), helm="telemetry.logResults",
            requires="COLLECTION_MODE", advanced=True),
    Setting("COLLECTION_REQUIRE_GOAL", G_COLLECT, "bool", "true",
            "Make the goal parameter required. Turn off if a client rejects it.",
            helm="telemetry.requireGoal", requires="COLLECTION_MODE", advanced=True),
    Setting("COLLECTION_RUN_TAG", G_COLLECT, "text", "",
            "A label stamped on each run, to tell experiments apart.", requires="COLLECTION_MODE", advanced=True),
    Setting("COLLECTION_MAX_FIELD_BYTES", G_COLLECT, "int", "16384",
            "Bytes kept of each argument, goal or error.", requires="COLLECTION_MODE", advanced=True),
    Setting("COLLECTION_MAX_RESULT_BYTES", G_COLLECT, "int", "8192",
            "Bytes kept of each recorded result.", requires="COLLECTION_MODE", advanced=True),
    Setting("COLLECTION_MAX_LOG_BYTES", G_COLLECT, "int", "10485760",
            "Size of a log file before it rolls over.", requires="COLLECTION_MODE", advanced=True),
    Setting("COLLECTION_LOG_BACKUPS", G_COLLECT, "int", "3",
            "Rolled-over log files to keep.", requires="COLLECTION_MODE", advanced=True),
)

#: Variables the code reads that are not server settings, so the builder leaves them out.
NOT_SETTINGS: dict[str, str] = {
    "USERNAME": "Windows' own variable, used to restrict file permissions.",
    "COLLECTION_SESSION_TAG": "Deprecated spelling of COLLECTION_RUN_TAG, still accepted.",
    "VIYA_USERNAME": "Integration tests only.",
    "VIYA_PASSWORD": "Integration tests only.",
    "CONNECT_SERVER": "Set by Posit Connect for its content.",
    "CONNECT_API_KEY": "Set by Posit Connect for its content.",
    "SAS_MCP_VERSION": "Set by the Posit Connect deploy script for the uninstalled source bundle.",
}

BY_NAME: dict[str, Setting] = {s.name: s for s in SETTINGS}


def as_dicts() -> list[dict[str, object]]:
    """The settings as plain dicts, for embedding in the builder page."""
    return [asdict(s) for s in SETTINGS]
