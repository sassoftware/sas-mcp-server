# Copyright © 2026, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""Look up the data sets a call reads in SAS Data Governance.

For each table the gate needs every column's privacy tag and analysis time,
the table's analysis time, and the steward's review status. The catalog keeps
these on separate instances, so one uncached lookup is three round trips:

1. find the table instance by its source URI (CAS:
   ``/dataTables/dataSources/cas~fs~<server>~fs~<caslib>/tables/<table>``;
   SAS library: ``.../Compute~fs~<context id>~fs~<LIBREF>/tables/<table>``),
   asking for the items in their detail form, which lists the table's column
   instances (``dataSetDataFields``) and review annotation
   (``dataSetDataSetAnnotations``). As search items this is several times
   faster than reading each table on its own;
2. for a SAS library table seen in several compute contexts, keep only the
   call's own context when the catalog has it;
3. read all the columns in one ``in(id, ...)`` request and, at the same time,
   the review status. SAS Data Governance keeps it in one of two places. A
   status set today is the table's own ``reviewStatus`` attribute; it carries
   no time, so the time and reviewer come from the table's history (one more
   request, only when the status isn't ``none``). Older approvals sit on a
   review annotation (``reviewStatus``, ``reviewTimestamp``, ``reviewer``)
   while the table's own attribute says ``none``. The table's own status wins.
   Also at the same time, the column types a steward set by hand: links
   marked ``userAssigned`` from a column to a semantic term, which leave the
   column's own ``informationPrivacy`` as the analysis set it. The gate trusts
   them as set on purpose: the term's tag replaces the column's.

Names are matched in their given, upper and lower case, because CAS and SAS
names are case-insensitive but the catalog's filters are not. A SAS library
table is matched in any compute context, preferring the call's own.

Results are cached per user and table for ``MCP_GOVERNANCE_CACHE_SECONDS``.
A failed lookup is never cached.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from datetime import datetime
from typing import Any

import httpx

from ..viya_client import filter_literal, logger, make_client
from .flows import TableRef
from .policy import Approval, ColumnFact, TableFacts

_DETAIL = "application/vnd.sas.metadata.instance.entity.detail+json"
_ADHOC = "application/vnd.sas.metadata.bot.adhoc+json"
_COLUMNS_PER_REQUEST = 40
#: Hand-set type links read per request; a column rarely has more than one.
_LINKS_PER_REQUEST = 200
_RELATIONSHIP = "application/vnd.sas.metadata.instance.relationship+json"
#: The tags a column can carry; any other term privacy (notSensitive) is none.
_TAGS = ("private", "sensitive", "candidate")
_LOOKUP_TIMEOUT = 30.0
_CACHE_SIZE = 2048


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _variants(name: str) -> list[str]:
    return list(dict.fromkeys((name, name.upper(), name.lower())))


def cas_resource_uri(server: str, caslib: str, table: str) -> str:
    return f"/dataTables/dataSources/cas~fs~{server}~fs~{caslib}/tables/{table}"


def _label_from_uri(uri: str, fallback: str) -> str:
    # .../dataSources/<kind>~fs~<server or context>~fs~<library>/tables/<table>
    try:
        source, table = uri.split("/dataSources/", 1)[1].split("/tables/", 1)
        return f"{source.split('~fs~')[-1]}.{table}"
    except (IndexError, ValueError):
        return fallback


class CatalogError(Exception):
    """The catalog could not answer."""


async def _nothing() -> str:
    return ""


class CatalogResolver:
    """Turns :class:`TableRef` s into :class:`TableFacts`, with a per-user cache."""

    def __init__(self, endpoint: str, cache_seconds: int = 300) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._ttl = cache_seconds
        self._cache: dict[tuple[str, tuple[str, ...]], tuple[float, list[TableFacts]]] = {}
        self._contexts: dict[str, str] = {}

    def link(self, instance_id: str) -> str:
        return f"{self._endpoint}/SASInformationCatalog/details/~fs~catalog~fs~instances~fs~{instance_id}"

    def clear(self) -> None:
        self._cache.clear()

    # --- public ------------------------------------------------------------------

    async def facts(self, refs: list[TableRef], token: str, user_key: str,
                    user_id: str | None = None) -> list[TableFacts]:
        """Facts for every ref, in order; one ref may match several tables."""
        out: list[list[TableFacts]] = [[] for _ in refs]
        todo: list[int] = []
        now = time.monotonic()
        for i, ref in enumerate(refs):
            hit = self._cache.get((user_key, ref.key))
            if hit is not None and now - hit[0] < self._ttl:
                out[i] = hit[1]
            else:
                todo.append(i)
        if todo:
            async with make_client(token) as client:
                results = await asyncio.gather(
                    *(self._one(client, refs[i], user_id) for i in todo), return_exceptions=True
                )
            for i, result in zip(todo, results, strict=True):
                if isinstance(result, BaseException):
                    reason = str(result) or type(result).__name__
                    logger.warning("governance: catalog lookup for %s failed: %s", refs[i].label, reason)
                    out[i] = [TableFacts(label=refs[i].label, error=reason)]
                    continue
                out[i] = result
                if self._ttl > 0:
                    self._remember((user_key, refs[i].key), result)
        return [f for group in out for f in group]

    async def start_analysis(self, token: str, facts: TableFacts) -> str:
        """Start the catalog's analysis of a CAS table; return the job id."""
        body = {
            "provider": "TABLE-BOT",
            "name": f"Privacy check for {facts.label}",
            "description": "Started by the SAS Viya MCP Server's privacy gate.",
            "resources": [{"uri": facts.resource_uri, "type": "CASMEMTable"}],
            "jobParameters": {"identifyLanguage": "1", "analyzeSentiment": "1", "getNLPSemanticID": "1"},
        }
        async with make_client(token) as client:
            resp = await client.post(
                f"{self._endpoint}/catalog/bots/adhocAnalysisJobs",
                json=body,
                headers={"Accept": _ADHOC, "Content-Type": _ADHOC},
                timeout=_LOOKUP_TIMEOUT,
            )
        if resp.status_code >= 400:
            raise CatalogError(f"HTTP {resp.status_code} starting the analysis")
        return str(resp.json().get("id", ""))

    # --- one reference ---------------------------------------------------------------

    def _remember(self, key: tuple[str, tuple[str, ...]], value: list[TableFacts]) -> None:
        self._cache.pop(key, None)
        while len(self._cache) >= _CACHE_SIZE:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = (time.monotonic(), value)

    async def _get(self, client: httpx.AsyncClient, path: str, *, params: dict[str, Any] | None = None,
                   item: str = "") -> dict[str, Any]:
        headers = {"Accept": "application/json"}
        if item:
            headers["Accept-Item"] = item
        resp = await client.get(
            f"{self._endpoint}{path}",
            params=params,
            headers=headers,
            timeout=_LOOKUP_TIMEOUT,
        )
        if resp.status_code == 403:
            raise CatalogError("your account may not read this entry in SAS Data Governance (HTTP 403)")
        if resp.status_code >= 400:
            raise CatalogError(f"HTTP {resp.status_code} from {path}")
        return resp.json()

    async def _instances(self, client: httpx.AsyncClient, flt: str, limit: int = 20,
                         item: str = "") -> list[dict[str, Any]]:
        data = await self._get(client, "/catalog/instances", params={"filter": flt, "limit": limit}, item=item)
        return list(data.get("items") or [])

    async def _hand_set_types(self, client: httpx.AsyncClient,
                              chunks: list[list[str]]) -> dict[str, tuple[datetime | None, str | None]]:
        """The type a steward set by hand on each column: when, and its tag.

        A hand-set type is a ``semanticClassifications`` relationship marked
        ``userAssigned`` from the column to a semantic term; it leaves the
        column's own ``informationPrivacy`` (the analysis's pick) as it was.
        The latest such link per column wins. Returns column ID -> (time,
        tag), the tag ``None`` for a term that isn't sensitive.
        """
        pages = await asyncio.gather(*(
            self._instances(
                client,
                "and(eq(definition,'semanticClassifications'),eq(attributes.userAssigned,true),in(endpoint1Id,"
                + ",".join(f"'{i}'" for i in chunk) + "))",
                limit=_LINKS_PER_REQUEST, item=_RELATIONSHIP,
            )
            for chunk in chunks
        ))
        latest: dict[str, tuple[datetime | None, str]] = {}
        for link in (link for page in pages for link in page):
            column, term = str(link.get("endpoint1Id") or ""), str(link.get("endpoint2Id") or "")
            when = parse_time(link.get("creationTimeStamp"))
            held = latest.get(column)
            if column and term and (held is None or (when and (held[0] is None or when > held[0]))):
                latest[column] = (when, term)
        if not latest:
            return {}
        term_ids = sorted({term for _, term in latest.values()})
        terms = await self._instances(client, "in(id," + ",".join(f"'{t}'" for t in term_ids) + ")",
                                      limit=len(term_ids))
        tags = {str(t.get("id")): str((t.get("attributes") or {}).get("informationPrivacy") or "").lower()
                for t in terms}
        if len(tags) < len(term_ids):
            raise CatalogError(f"read {len(tags)} of {len(term_ids)} hand-set column types")
        return {column: (when, tags[term] if tags[term] in _TAGS else None)
                for column, (when, term) in latest.items()}

    async def _context_id(self, client: httpx.AsyncClient, name: str) -> str:
        if name not in self._contexts:
            data = await self._get(
                client, "/compute/contexts", params={"filter": f"eq(name,'{filter_literal(name)}')", "limit": 5}
            )
            items = data.get("items") or []
            self._contexts[name] = str(items[0].get("id", "")) if items else ""
        return self._contexts[name]

    async def _one(self, client: httpx.AsyncClient, ref: TableRef, user_id: str | None) -> list[TableFacts]:
        if ref.kind == "catalog":
            if ref.instance_id:
                flt = f"in(id,'{filter_literal(ref.instance_id)}')"
            else:
                flt = f"eq(resourceId,'{filter_literal(ref.resource_uri)}')"
            hits = await self._records(client, flt)
            if not hits:
                return [TableFacts(label=ref.label, found=False, resource_uri=ref.resource_uri)]
            return list(await asyncio.gather(*(self._table(client, h, ref.label) for h in hits)))

        if ref.kind == "cas":
            library = ref.library
            if library.lower() == "casuser":
                if not user_id:
                    return [TableFacts(label=ref.label, unknown="CASUSER belongs to a user the gate couldn't identify")]
                library = f"CASUSER({user_id})"
            uris = [cas_resource_uri(ref.server, lib, tab)
                    for lib in _variants(library) for tab in _variants(ref.table)]
            flt = "and(eq(type,'casTable'),in(resourceId," + ",".join(f"'{filter_literal(u)}'" for u in uris) + "))"
            hits = await self._records(client, flt)
            if not hits:
                return [TableFacts(label=ref.label, found=False,
                                   resource_uri=cas_resource_uri(ref.server, library, ref.table))]
            return list(await asyncio.gather(*(self._table(client, h, ref.label) for h in hits)))

        # A SAS library table, in whichever compute context the catalog saw it.
        # The call's own context is looked up alongside (once per process), so
        # only its entry is read further when the catalog has one.
        tails = [f"~fs~{ref.library.upper()}/tables/{tab}" for tab in _variants(ref.table)]
        ends = ",".join(f"endsWith(resourceId,'{filter_literal(t)}')" for t in tails)
        flt = f"and(eq(type,'sasTable'),or({ends}))" if len(tails) > 1 else f"and(eq(type,'sasTable'),{ends})"
        hits, ctx_id = await asyncio.gather(
            self._records(client, flt, limit=50),
            self._context_id(client, ref.context) if ref.context else _nothing(),
        )
        if not hits:
            return [TableFacts(label=ref.label, found=False)]
        own = [h for h in hits if ctx_id and f"Compute~fs~{ctx_id}~fs~" in str(h.get("resourceId") or "")]
        return list(await asyncio.gather(*(self._table(client, h, ref.label) for h in own or hits)))

    async def _status_change(self, client: httpx.AsyncClient, instance_id: str, status: str) -> Approval | None:
        """The table's own review status, and when and by whom it was set.

        The table records no review time, so it comes from the instance's
        history (newest first): the oldest entry of the leading run that
        already carries the current status.
        """
        if not status or status == "none":
            return None
        data = await self._get(client, f"/catalog/instances/{instance_id}/history", params={"limit": 50})
        reviewed, reviewer = None, ""
        for item in data.get("items") or []:
            if str((item.get("attributes") or {}).get("reviewStatus") or "").lower() != status:
                break
            reviewed, reviewer = parse_time(item.get("modifiedTimeStamp")), str(item.get("modifiedBy") or "")
        return Approval(status=status, reviewed=reviewed, reviewer=reviewer)

    async def _records(self, client: httpx.AsyncClient, flt: str, limit: int = 20) -> list[dict[str, Any]]:
        """Matching instances in their detail form: resourceId and relationships.

        Asked for as the items of a search, the detail form costs 0.4-0.9 s on
        our test system; read one instance at a time it cost 0.9-3.9 s, most
        for SAS library tables with hundreds of relationships.
        """
        data = await self._get(client, "/catalog/instances", params={"filter": flt, "limit": limit}, item=_DETAIL)
        items = list(data.get("items") or [])
        count = data.get("count")
        # An entry the caller may not read is counted but left out of the
        # items (read on its own, it answers 403): never mistake it for none.
        if isinstance(count, int) and len(items) < min(count, limit):
            raise CatalogError("your account may not read this entry in SAS Data Governance "
                               f"({count - len(items)} of {count} matches hidden)")
        return items

    async def _table(self, client: httpx.AsyncClient, table: dict[str, Any], fallback: str) -> TableFacts:
        instance_id = str(table.get("id") or "")
        uri = str(table.get("resourceId") or "")
        label = _label_from_uri(uri, fallback)
        rels = table.get("relationships") or []
        column_ids = [str(r["endpointId"]) for r in rels if r.get("definition") == "dataSetDataFields"]
        note_ids = [str(r["endpointId"]) for r in rels if r.get("definition") == "dataSetDataSetAnnotations"]
        chunks = [column_ids[k:k + _COLUMNS_PER_REQUEST] for k in range(0, len(column_ids), _COLUMNS_PER_REQUEST)]
        table_status = str((table.get("attributes") or {}).get("reviewStatus") or "").lower()
        column_pages, notes, status_change, hand_set = await asyncio.gather(
            asyncio.gather(*(
                self._instances(client, "in(id," + ",".join(f"'{i}'" for i in chunk) + ")", limit=len(chunk))
                for chunk in chunks
            )),
            asyncio.gather(*(self._get(client, f"/catalog/instances/{n}") for n in note_ids)),
            self._status_change(client, instance_id, table_status),
            self._hand_set_types(client, chunks),
        )
        columns = []
        for page in column_pages:
            for col in page:
                attrs = col.get("attributes") or {}
                privacy = attrs.get("informationPrivacy")
                fact = ColumnFact(
                    name=str(col.get("name", "")),
                    privacy=str(privacy).lower() if privacy else None,
                    analysed=bool(attrs.get("analysisTimeStamp")),
                    created=parse_time(col.get("creationTimeStamp")),
                    modified=parse_time(col.get("modifiedTimeStamp")),
                )
                if str(col.get("id")) in hand_set:
                    # Trusted as set on purpose: a steward's type replaces the
                    # analysis's, and counts as a classification of its own.
                    assigned, tag = hand_set[str(col.get("id"))]
                    fact = replace(fact, privacy=tag, analysed=True, assigned=assigned)
                columns.append(fact)
        if len(columns) < len(column_ids):
            raise CatalogError(f"read {len(columns)} of {len(column_ids)} columns of {label}")
        # The status as SAS Data Governance sets it today, on the table itself.
        # Earlier releases kept it on a review annotation; those approvals
        # still count while the table's own status says nothing.
        approval = status_change
        for note in notes if approval is None else ():
            attrs = note.get("attributes") or {}
            status = str(attrs.get("reviewStatus") or "").lower()
            if status and status != "none":
                candidate = Approval(status=status, reviewed=parse_time(attrs.get("reviewTimestamp")),
                                     reviewer=str(attrs.get("reviewer") or ""))
                if approval is None or (candidate.reviewed and (approval.reviewed is None
                                                                or candidate.reviewed > approval.reviewed)):
                    approval = candidate
        return TableFacts(
            label=label,
            instance_id=instance_id,
            link=self.link(instance_id),
            analysed=parse_time((table.get("attributes") or {}).get("analysisTimeStamp")),
            columns=tuple(sorted(columns, key=lambda c: c.name.lower())),
            approval=approval,
            resource_uri=uri,
        )
