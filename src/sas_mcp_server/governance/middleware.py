# Copyright © 2026, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""The privacy gate as FastMCP middleware: one check before every tool call."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastmcp import Context
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.base import ToolResult  # pyright: ignore[reportMissingImports]
from mcp.types import TextContent

from ..user_log import resolve_user_id
from ..viya_client import logger
from .catalog import CatalogResolver
from .flow_registry import extract
from .policy import ALLOW, ANALYZE, BLOCK, NOTE, Decision, GateSettings, TableFacts, decide

GATED_BY = "MCP_GOVERNANCE_PRIVACY"
# A table's analysis is started at most once in this many seconds.
_ANALYSIS_QUIET = 900.0


class GovernanceMiddleware(Middleware):
    """Check the data a tool call reads against SAS Data Governance first."""

    def __init__(self, settings: GateSettings, get_token: Callable[[Context], Awaitable[str]],
                 resolver: CatalogResolver) -> None:
        self.settings = settings
        self._get_token = get_token
        self.resolver = resolver
        self._analyses: dict[str, tuple[float, str]] = {}
        self._started: list[float] = []
        self.counts: dict[str, int] = {ALLOW: 0, NOTE: 0, ANALYZE: 0, BLOCK: 0}

    async def on_call_tool(self, context: MiddlewareContext, call_next: CallNext) -> Any:
        tool = str(getattr(context.message, "name", "") or "")
        args = getattr(context.message, "arguments", None) or {}
        found = extract(tool, args)
        if found.empty:
            return await call_next(context)
        ctx = context.fastmcp_context
        if ctx is None:  # outside a request there is nobody to check for
            return await call_next(context)
        token = await self._get_token(ctx)
        user_id = await resolve_user_id(token)
        user_key = user_id or hashlib.sha256((token or "").encode("utf-8")).hexdigest()[:24]
        facts = [TableFacts(label=f"{tool} call", unknown=reason) for reason in found.unknown]
        if found.refs:
            facts += await self.resolver.facts(found.refs, token, user_key, user_id)
        decision = decide(self.settings, facts)
        self.counts[decision.outcome] += 1
        self._log(tool, user_id, decision)
        if self.settings.audit or decision.outcome == ALLOW:
            return await call_next(context)
        if decision.outcome == NOTE:
            return self._with_note(await call_next(context), decision)
        analyses = await self._analyse(token, decision, facts) if decision.outcome == ANALYZE else []
        return self._refusal(tool, decision, analyses)

    # --- outcomes ------------------------------------------------------------------

    def _log(self, tool: str, user_id: str | None, decision: Decision) -> None:
        shown = "; ".join(decision.reasons) or "; ".join(f"{t.label}: {', '.join(t.reasons)}" for t in decision.tables)
        logger.info(
            "governance%s: %s %s (user: %s) %s",
            " (audit)" if self.settings.audit else "",
            decision.outcome, tool, user_id or "unknown", shown,
        )

    def _tables(self, decision: Decision) -> list[dict[str, Any]]:
        return [
            {k: v for k, v in {
                "table": t.label, "outcome": t.outcome, "reasons": t.reasons,
                "tagged_columns": t.tagged or None, "catalog_link": t.link or None,
            }.items() if v is not None}
            for t in decision.tables
        ]

    def _with_note(self, result: Any, decision: Decision) -> Any:
        noted = [t for t in decision.tables if t.outcome == NOTE]
        lines = [f"{t.label}: {'; '.join(t.reasons)}" + (f" ({t.link})" if t.link else "") for t in noted]
        text = "SAS Data Governance note. " + " ".join(lines)
        if isinstance(result, ToolResult):
            result.content = [*result.content, TextContent(type="text", text=text)]
            result.meta = {**(result.meta or {}), "governance": {"outcome": NOTE, "tables": self._tables(decision)}}
        return result

    async def _analyse(self, token: str, decision: Decision, facts: list[TableFacts]) -> list[dict[str, str]]:
        """Start the catalog's analysis of each table that needs one, within the limits."""
        out: list[dict[str, str]] = []
        now = time.monotonic()
        self._started = [t for t in self._started if now - t <= 3600]
        # decide() keeps the order of the facts, one verdict each.
        for verdict, f in zip(decision.tables, facts, strict=True):
            if not verdict.analyze:
                continue
            entry = {"table": f.label}
            recent = self._analyses.get(f.resource_uri)
            if not f.resource_uri or "cas~fs~" not in f.resource_uri:
                entry["status"] = "not_started"
                entry["message"] = ("The gate can only start an analysis of a CAS table. "
                                    "Ask a data steward to analyse it.")
            elif recent and now - recent[0] < _ANALYSIS_QUIET:
                entry["status"] = "running"
                entry["job_id"] = recent[1]
            elif len(self._started) >= self.settings.analyze_limit:
                entry["status"] = "not_started"
                entry["message"] = (f"The server has started {self.settings.analyze_limit} analyses in the last "
                                    "hour, its limit (MCP_GOVERNANCE_ANALYZE_LIMIT). Try again later.")
            else:
                try:
                    job = await self.resolver.start_analysis(token, f)
                except Exception as exc:  # noqa: BLE001 - the refusal reports it
                    entry["status"] = "not_started"
                    entry["message"] = f"Starting the analysis failed: {exc}"
                else:
                    self._analyses[f.resource_uri] = (now, job)
                    self._started.append(now)
                    entry["status"] = "started"
                    entry["job_id"] = job
            out.append(entry)
        return out

    def _refusal(self, tool: str, decision: Decision, analyses: list[dict[str, str]]) -> ToolResult:
        started = [a for a in analyses if a.get("job_id")]
        if decision.outcome == ANALYZE and started:
            ask = ("SAS Data Governance hasn't analysed this data yet, so the server started the analysis "
                   "(see analyses; catalog_get_adhoc_analysis reports its progress). Tell the user, and try "
                   "again when the analysis has finished; it then decides on the data's privacy tags.")
        else:
            ask = ("This server checks the data a tool reads against SAS Data Governance first, and this data "
                   "didn't pass. Explain the reasons to the user, with the catalog link where there is one: a "
                   "data steward can review the table. Do not retry, and do not try to read the same data "
                   "another way.")
        refusal: dict[str, Any] = {
            "status": "refused",
            "reason": "governance",
            "tool": tool,
            "outcome": decision.outcome,
            "gated_by": GATED_BY,
            "tables": self._tables(decision),
            "message": ask,
        }
        if analyses:
            refusal["analyses"] = analyses
        return ToolResult(
            content=[TextContent(type="text", text=json.dumps(refusal))],
            structured_content=refusal,
            is_error=True,
        )
