# Copyright © 2026, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""What data each tool reads, as the privacy gate sees it.

Every tool has a class in :data:`FLOWS`, by how data flows through it, and a
test fails when a tool has none, so a new tool can't slip past the gate:

``rows``
    Returns rows or values of a table. Its tables come from its arguments.
``derived``
    Reads a table without returning rows, but what it produces is derived from
    the table (a scored table, a report, a model project), so it is gated the
    same way.
``output``
    Returns earlier output: a job log, a file, an exported report, a score
    execution. Where that output came from can't be traced yet, so it is
    unknown data.
``code``
    Runs SAS code. The gate doesn't read SAS code yet, so it is unknown data.
``input``
    Takes data the user supplied (typed values, an upload). Nothing to check.
``metadata``
    Reads or changes metadata only: listings, column names and types, the
    glossary, decisioning content, models. Nothing to check.

An unclassified tool is unknown data, never allowed by default.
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


_OUTPUT = unknown("it returns earlier output, and the gate can't trace where that came from yet")
_CODE = unknown("it runs SAS code, and the gate doesn't read SAS code yet")
_PERFORMANCE = unknown("it reads the tables a performance definition names by prefix, which the gate can't list yet")

_EXPLICIT: dict[str, Flow] = {
    # Returns rows or values.
    "get_castable_data": Flow(ROWS, cas_table()),
    "get_compute_table_data": Flow(ROWS, compute_table),
    "query_data": Flow(ROWS, query_tables),
    "catalog_download_table_profile": Flow(ROWS, catalog_instance),
    # Reads a table; what it produces is derived from it.
    "score_table": Flow(DERIVED, cas_table(server="")),
    "test_score_model": Flow(DERIVED, cas_table(server="")),
    "validate_published_model": Flow(DERIVED, cas_table(server="")),
    "save_castable": Flow(DERIVED, cas_table()),
    "promote_table_to_memory": Flow(DERIVED, cas_table()),
    "create_ml_project": Flow(DERIVED, cas_table()),
    "create_segmentation_tree_from_table": Flow(DERIVED, segmentation_source),
    "register_model": Flow(DERIVED, model_training_data),
    "create_report": Flow(DERIVED, report_operations),
    "apply_report_operations": Flow(DERIVED, report_operations),
    "create_performance_definition": Flow(DERIVED, _PERFORMANCE),
    "run_performance_definition": Flow(DERIVED, _PERFORMANCE),
    # Returns earlier output.
    "get_job_log": Flow(OUTPUT, _OUTPUT),
    "download_file": Flow(OUTPUT, _OUTPUT),
    "export_report": Flow(OUTPUT, _OUTPUT),
    "get_score_execution": Flow(OUTPUT, _OUTPUT),
    # Runs code.
    "execute_sas_code": Flow(CODE, _CODE),
    "submit_batch_job": Flow(CODE, _CODE),
    # Data the user supplies.
    "score_data": Flow(INPUT),
    "upload_inline_data": Flow(INPUT),
    "upload_data": Flow(INPUT),
    "upload_file": Flow(INPUT),
}

# Metadata only. Each was checked against what it returns: names, types,
# counts, statuses, definitions and content, never a table's rows or values.
_METADATA = (
    # compute and status
    "delete_compute_session", "list_compute_contexts", "list_compute_sessions", "reset_compute_session",
    "server_status",
    # discovery: catalog search and listings, column names and types, table info
    "catalog_find_instance", "catalog_get_adhoc_analysis", "catalog_get_agent_history", "catalog_list_agents",
    "catalog_run_adhoc_analysis", "catalog_run_agent", "catalog_search", "catalog_search_helper",
    "get_castable_columns", "get_castable_info", "list_cas_servers", "list_caslibs", "list_castables",
    "list_compute_columns", "list_compute_libraries", "list_compute_tables", "list_source_tables",
    # files and folders, by name
    "create_folder", "drop_castable", "find_folder", "list_files",
    # reports: definitions, not data
    "copy_report", "delete_report", "describe_report_objects", "get_report", "get_report_outline", "list_reports",
    # jobs
    "cancel_job", "get_job_status", "list_jobs",
    # machine learning: projects already gated when created
    "list_ml_projects", "publish_ml_champion_model", "register_ml_champion_model", "run_ml_project",
    # models and scoring metadata
    "get_mas_module_step_signature", "get_model", "list_mas_modules", "list_model_versions",
    "list_published_models", "list_publishing_destinations", "list_registered_models",
    # decisioning content
    "activate_lookup_table", "copy_decisioning_asset", "create_business_rule", "create_business_ruleset",
    "create_decision_flow", "create_lookup_table", "delete_business_rule", "delete_business_ruleset",
    "delete_decision_flow", "delete_decisioning_asset", "get_business_rule", "get_business_ruleset",
    "get_decision_flow", "get_decision_flow_code", "get_decision_flow_revision", "get_decisioning_asset",
    "get_decisioning_asset_code", "get_lookup_table", "list_business_rules", "list_business_ruleset_revisions",
    "list_business_rulesets", "list_decision_flow_revisions", "list_decision_flows",
    "list_decisioning_asset_revisions", "list_decisioning_assets", "lock_business_ruleset_revision",
    "lock_decision_flow_revision", "lock_decisioning_asset_revision", "publish_decision_flow",
    "update_business_rule", "update_business_ruleset", "update_decision_flow", "update_lookup_table",
    "validate_decision_expression", "create_code_file", "create_custom_function", "create_segmentation_tree",
    "create_value_list", "update_code_file", "update_custom_function", "update_segmentation_tree",
    "update_value_list_entries", "validate_custom_function",
    # glossary
    "assign_glossary_term", "create_glossary_term", "create_glossary_term_type", "delete_glossary_term",
    "delete_glossary_term_type", "get_glossary_term", "get_glossary_term_type", "import_glossary_terms",
    "list_glossary_term_types", "list_glossary_terms", "list_table_terms", "list_term_assets",
    "search_glossary_terms", "unassign_glossary_term", "update_glossary_term", "update_glossary_term_type",
    # model lifecycle
    "create_model_project", "delete_kpi_alert_rule", "describe_analytic_store", "get_project_kpis",
    "list_model_projects", "list_model_repositories", "publish_model", "set_kpi_alert_rule",
    "set_project_champion",
)

FLOWS: dict[str, Flow] = {**{name: Flow(METADATA) for name in _METADATA}, **_EXPLICIT}

_UNCLASSIFIED = unknown("the gate has no record of what data this tool reads")


def extract(tool: str, args: Mapping[str, Any] | None) -> Extraction:
    """The data sets a call to *tool* with *args* reads."""
    flow = FLOWS.get(tool)
    extractor = _UNCLASSIFIED if flow is None else flow.extract
    if extractor is None:
        return Extraction()
    return extractor(args or {})
