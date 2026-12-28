# Copyright © 2026, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""What a tool call reads, as the privacy gate sees it.

The types the gate passes around (:class:`TableRef`, :class:`Extraction`,
:class:`Flow`) and the extractors that find the tables in a call's arguments.
Which tool uses which extractor is the table in :mod:`.flow_registry`.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .fedsql import Unreadable, tables_read

ROWS = "rows"
DERIVED = "derived"
OUTPUT = "output"
CODE = "code"
INPUT = "input"
METADATA = "metadata"

DEFAULT_CAS_SERVER = "cas-shared-default"


@dataclass(frozen=True)
class TableRef:
    """One data set a call reads.

    ``kind`` is ``cas`` (server, library = caslib, table), ``compute``
    (context, library = libref, table) or ``catalog`` (a catalog
    ``instance_id`` or source ``resource_uri``).
    """

    kind: str
    library: str = ""
    table: str = ""
    server: str = ""
    context: str = ""
    instance_id: str = ""
    resource_uri: str = ""

    @property
    def label(self) -> str:
        if self.kind == "catalog":
            return self.resource_uri.rsplit("/", 1)[-1] if self.resource_uri else f"catalog instance {self.instance_id}"
        return f"{self.library}.{self.table}"

    @property
    def key(self) -> tuple[str, ...]:
        return (self.kind, self.server.lower(), self.context.lower(), self.library.lower(),
                self.table.lower(), self.instance_id, self.resource_uri)


@dataclass
class Extraction:
    """The data sets a call reads, and what the gate couldn't identify."""

    refs: list[TableRef] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.refs and not self.unknown


Extractor = Callable[[Mapping[str, Any]], Extraction]


@dataclass(frozen=True)
class Flow:
    kind: str
    extract: Extractor | None = None


def _text(args: Mapping[str, Any], key: str) -> str:
    value = args.get(key)
    return value.strip() if isinstance(value, str) else ""


def cas_table(server: str = "server_id", library: str = "caslib_name", table: str = "table_name") -> Extractor:
    """A CAS table named by three arguments; the server defaults like the tools do."""

    def extract(args: Mapping[str, Any]) -> Extraction:
        lib, tab = _text(args, library), _text(args, table)
        if not lib or not tab:
            return Extraction()
        return Extraction(refs=[TableRef("cas", lib, tab, server=_text(args, server) or DEFAULT_CAS_SERVER)])

    return extract


def compute_table(args: Mapping[str, Any]) -> Extraction:
    lib, tab = _text(args, "library_name"), _text(args, "table_name")
    if not lib or not tab:
        return Extraction()
    return _compute_refs([(lib, tab)], _text(args, "compute_context_name"))


def _compute_refs(names: list[tuple[str, str]], context: str) -> Extraction:
    out = Extraction()
    for lib, tab in names:
        if lib.upper() == "WORK":
            out.unknown.append(f"{lib}.{tab} is a WORK table: earlier output the gate can't trace yet")
        else:
            out.refs.append(TableRef("compute", lib, tab, context=context))
    return out


def query_tables(args: Mapping[str, Any]) -> Extraction:
    """The tables a ``query_data`` FedSQL query reads, on its target tier."""
    query = _text(args, "query")
    try:
        names = tables_read(query)
    except Unreadable as exc:
        return Extraction(unknown=[f"the query can't be read in full: {exc}"])
    target = _text(args, "target") or "cas"
    out = Extraction()
    qualified: list[tuple[str, str]] = []
    for lib, tab in names:
        if lib is None:
            out.unknown.append(f"{tab} has no library, so the gate can't tell which table it is")
        else:
            qualified.append((lib, tab))
    if target == "compute":
        more = _compute_refs(qualified, _text(args, "compute_context_name"))
        out.refs += more.refs
        out.unknown += more.unknown
    else:
        out.refs += [TableRef("cas", lib, tab, server=DEFAULT_CAS_SERVER) for lib, tab in qualified]
    return out


def catalog_instance(args: Mapping[str, Any]) -> Extraction:
    iid, uri = _text(args, "instance_id"), _text(args, "resource_uri")
    if iid:
        return Extraction(refs=[TableRef("catalog", instance_id=iid)])
    if uri:
        return Extraction(refs=[TableRef("catalog", resource_uri=uri)])
    return Extraction()


def _report_cas_refs(value: Any, out: list[TableRef]) -> None:
    if isinstance(value, Mapping):
        cas = value.get("cas")
        if isinstance(cas, Mapping) and cas.get("library") and cas.get("table"):
            out.append(TableRef("cas", str(cas["library"]), str(cas["table"]),
                                server=str(cas.get("server") or DEFAULT_CAS_SERVER)))
        for item in value.values():
            _report_cas_refs(item, out)
    elif isinstance(value, list | tuple):
        for item in value:
            _report_cas_refs(item, out)


def report_operations(args: Mapping[str, Any]) -> Extraction:
    """The CAS tables report operations bind (``addData``, ``changeData`` ...)."""
    ops = args.get("operations")
    if isinstance(ops, str):
        try:
            ops = json.loads(ops)
        except ValueError:
            return Extraction(unknown=["the report operations can't be read"])
    refs: list[TableRef] = []
    _report_cas_refs(ops, refs)
    return Extraction(refs=list({r.key: r for r in refs}.values()))


def segmentation_source(args: Mapping[str, Any]) -> Extraction:
    return cas_table()(args)


def model_training_data(args: Mapping[str, Any]) -> Extraction:
    return cas_table(server="", library="data_caslib", table="data_table")(args)


def unknown(reason: str) -> Extractor:
    def extract(args: Mapping[str, Any]) -> Extraction:
        return Extraction(unknown=[reason])

    return extract
