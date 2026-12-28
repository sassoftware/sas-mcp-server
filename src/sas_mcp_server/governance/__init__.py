# Copyright © 2026, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""The catalog privacy gate (opt-in).

Before a tool call runs, the gate finds the data sets it would read
(:mod:`.flow_registry`), looks each one up in SAS Data Governance (:mod:`.catalog`)
and decides (:mod:`.policy`): allow, allow with a note, start an analysis, or
refuse. ``MCP_GOVERNANCE_MODE=audit`` logs every decision and lets every call
run.

It is installed only when ``MCP_GOVERNANCE_PRIVACY`` names at least one tag.
Without it there is no middleware, no extraction and no catalog request.

This first phase covers the tools that name their tables, and ``query_data``'s
FedSQL. SAS code, and output whose source can't be traced (job logs, files,
exported reports), are unknown data: ``MCP_GOVERNANCE_ON_UNKNOWN`` decides
them, which by default refuses them while the gate enforces.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastmcp import Context, FastMCP

from ..viya_client import logger
from .catalog import CatalogResolver
from .flow_registry import FLOWS, extract
from .middleware import GovernanceMiddleware
from .policy import GateSettings, advisory_warnings, decide

__all__ = [
    "FLOWS",
    "CatalogResolver",
    "GateSettings",
    "GovernanceMiddleware",
    "decide",
    "extract",
    "install_governance",
    "settings_from_config",
]


def settings_from_config() -> GateSettings:
    """The gate's settings as :mod:`sas_mcp_server.config` read them."""
    from .. import config

    return GateSettings(
        tags=frozenset(t for t in config.MCP_GOVERNANCE_PRIVACY.split(",") if t),
        mode=config.MCP_GOVERNANCE_MODE,
        on_flagged=config.MCP_GOVERNANCE_ON_FLAGGED,
        approved_status=frozenset(config.MCP_GOVERNANCE_APPROVED_STATUS.split(",")),
        approval_valid=config.MCP_GOVERNANCE_APPROVAL_VALID,
        approval_max_age_days=config.MCP_GOVERNANCE_APPROVAL_MAX_AGE_DAYS,
        on_unanalyzed=config.MCP_GOVERNANCE_ON_UNANALYZED,
        analyze_limit=config.MCP_GOVERNANCE_ANALYZE_LIMIT,
        on_unknown=config.MCP_GOVERNANCE_ON_UNKNOWN,
        on_error=config.MCP_GOVERNANCE_ON_ERROR,
        cache_seconds=config.MCP_GOVERNANCE_CACHE_SECONDS,
    )


def install_governance(
    mcp: FastMCP,
    get_token: Callable[[Context], Awaitable[str]],
    settings: GateSettings | None = None,
) -> GovernanceMiddleware | None:
    """Add the gate to *mcp* when a tag is selected; return it, or ``None`` when off.

    Install it after authentication, so the gate has the caller's token, and
    after any tool renaming, so it sees the real tool names.
    """
    settings = settings or settings_from_config()
    if not settings.enabled:
        return None
    from ..config import VIYA_ENDPOINT

    gate = GovernanceMiddleware(settings, get_token, CatalogResolver(VIYA_ENDPOINT, settings.cache_seconds))
    mcp.add_middleware(gate)
    logger.info(
        "Catalog privacy gate on (%s): tags %s; tagged %s, unanalysed %s, unknown %s, catalog error %s",
        settings.mode, ",".join(sorted(settings.tags)), settings.on_flagged, settings.on_unanalyzed,
        settings.on_unknown, settings.on_error,
    )
    for warning in advisory_warnings(settings):
        logger.warning("%s", warning)
    return gate
