# Copyright © 2026, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""The catalog privacy gate: policy, FedSQL reading, tool classes, catalog lookups, middleware."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlsplit

import pytest
from fastmcp import Client, Context, FastMCP

from sas_mcp_server import tools
from sas_mcp_server.governance import install_governance
from sas_mcp_server.governance.catalog import CatalogResolver, cas_resource_uri
from sas_mcp_server.governance.fedsql import Unreadable, tables_read
from sas_mcp_server.governance.flow_registry import FLOWS, extract
from sas_mcp_server.governance.flows import TableRef
from sas_mcp_server.governance.middleware import GovernanceMiddleware
from sas_mcp_server.governance.policy import (
    ALLOW,
    ANALYZE,
    BLOCK,
    NOTE,
    Approval,
    ColumnFact,
    GateSettings,
    TableFacts,
    advisory_warnings,
    decide,
    decide_table,
)
from sas_mcp_server.user_log import clear_user_cache

ALL = frozenset({"private", "sensitive", "candidate"})
T0 = datetime(2026, 10, 1, tzinfo=UTC)
LATER = T0 + timedelta(days=30)


def facts(*cols: ColumnFact, approval: Approval | None = None, analysed: datetime | None = T0, **kw) -> TableFacts:
    return TableFacts(label=kw.pop("label", "HR.EMP"), columns=cols, approval=approval, analysed=analysed, **kw)


def col(name: str, privacy: str | None = None, *, analysed: bool = True, at: datetime = T0) -> ColumnFact:
    return ColumnFact(name=name, privacy=privacy, analysed=analysed, created=at, modified=at)


# --- policy ----------------------------------------------------------------------


def test_untagged_analysed_table_is_allowed():
    assert decide_table(GateSettings(tags=ALL), facts(col("ID"), col("AMOUNT"))).outcome == ALLOW


def test_only_selected_tags_count():
    table = facts(col("CITY", "candidate"))
    assert decide_table(GateSettings(tags=frozenset({"private"})), table).outcome == ALLOW
    assert decide_table(GateSettings(tags=frozenset({"candidate"})), table).outcome == BLOCK


def test_tags_are_read_per_column_not_from_the_table():
    # A private and a candidate column: with only candidate selected, the candidate one still blocks.
    table = facts(col("AGE", "private"), col("CITY", "candidate"))
    verdict = decide_table(GateSettings(tags=frozenset({"candidate"})), table)
    assert verdict.outcome == BLOCK
    assert verdict.tagged == {"CITY": "candidate"}


@pytest.mark.parametrize(("on_flagged", "expected"), [("block", BLOCK), ("note", NOTE), ("approved", BLOCK)])
def test_tagged_data_policy(on_flagged, expected):
    assert decide_table(GateSettings(tags=ALL, on_flagged=on_flagged), facts(col("AGE", "private"))).outcome == expected


def test_approval_allows_tagged_data():
    table = facts(col("AGE", "private"), approval=Approval("approved", LATER, "steward"))
    verdict = decide_table(GateSettings(tags=ALL, on_flagged="approved"), table)
    assert verdict.outcome == ALLOW
    assert "approved on 2026-10-31" in verdict.reasons[0]


def test_another_review_status_is_not_approval():
    table = facts(col("AGE", "private"), approval=Approval("review", LATER))
    verdict = decide_table(GateSettings(tags=ALL, on_flagged="approved"), table)
    assert verdict.outcome == BLOCK
    assert "review status: review" in verdict.reasons[0]


def test_the_approved_statuses_are_a_list_and_every_other_status_blocks():
    s = GateSettings(tags=ALL, on_flagged="approved", approved_status=frozenset({"approved", "certified"}))
    for status, outcome in (("approved", ALLOW), ("certified", ALLOW), ("warning", BLOCK), ("flagged", BLOCK),
                            ("review", BLOCK), ("none", BLOCK), ("something-new", BLOCK)):
        table = facts(col("AGE", "private"), approval=Approval(status, LATER))
        assert decide_table(s, table).outcome == outcome, status


def test_structure_rule_counts_a_type_set_by_hand_after_the_approval():
    approved = Approval("approved", LATER)
    s = GateSettings(tags=ALL, on_flagged="approved")
    after = LATER + timedelta(hours=1)
    # A plain column a steward typed as private after the approval voids it ...
    retyped = ColumnFact("NOTE", "private", created=T0, modified=T0, assigned=after)
    verdict = decide_table(s, facts(col("AGE", "private"), retyped, approval=approved))
    assert verdict.outcome == BLOCK and "NOTE added, changed or retyped after" in verdict.reasons[0]
    # ... a tag taken away after it doesn't, and one set before it doesn't either.
    untagged = ColumnFact("FIRST_NAME", None, created=T0, modified=T0, assigned=after)
    earlier = ColumnFact("IP", "candidate", created=T0, modified=T0, assigned=T0 + timedelta(days=1))
    assert decide_table(s, facts(col("AGE", "private"), untagged, earlier, approval=approved)).outcome == ALLOW


def test_structure_rule_keeps_approval_after_a_new_analysis_that_changed_nothing():
    table = facts(col("AGE", "private"), approval=Approval("approved", LATER), analysed=LATER + timedelta(days=5))
    assert decide_table(GateSettings(tags=ALL, on_flagged="approved"), table).outcome == ALLOW


def test_structure_rule_voids_approval_when_a_tagged_column_changed():
    new = col("IBAN", "private", at=LATER + timedelta(days=1))
    table = facts(col("AGE", "private"), new, approval=Approval("approved", LATER))
    verdict = decide_table(GateSettings(tags=ALL, on_flagged="approved"), table)
    assert verdict.outcome == BLOCK
    assert "IBAN added, changed or retyped after the approval of 2026-10-31" in verdict.reasons[0]


def test_structure_rule_ignores_a_new_untagged_column():
    table = facts(col("AGE", "private"), col("LOSS_RATIO", at=LATER + timedelta(days=1)),
                  approval=Approval("approved", LATER))
    assert decide_table(GateSettings(tags=ALL, on_flagged="approved"), table).outcome == ALLOW


def test_analysis_rule_voids_approval_after_any_new_analysis():
    table = facts(col("AGE", "private"), approval=Approval("approved", LATER), analysed=LATER + timedelta(days=5))
    verdict = decide_table(GateSettings(tags=ALL, on_flagged="approved", approval_valid="analysis"), table)
    assert verdict.outcome == BLOCK
    assert "analysed again since the approval" in verdict.reasons[0]


def test_always_rule_keeps_approval_whatever_changed():
    new = col("IBAN", "private", at=LATER + timedelta(days=1))
    table = facts(new, approval=Approval("approved", LATER), analysed=LATER + timedelta(days=5))
    assert decide_table(GateSettings(tags=ALL, on_flagged="approved", approval_valid="always"), table).outcome == ALLOW


def test_approval_max_age():
    table = facts(col("AGE", "private"), approval=Approval("approved", T0))
    s = GateSettings(tags=ALL, on_flagged="approved", approval_max_age_days=30)
    assert decide_table(s, table, now=T0 + timedelta(days=10)).outcome == ALLOW
    verdict = decide_table(s, table, now=T0 + timedelta(days=45))
    assert verdict.outcome == BLOCK
    assert "older than 30 days" in verdict.reasons[0]


@pytest.mark.parametrize(("policy", "expected"), [("block", BLOCK), ("analyze", ANALYZE), ("note", NOTE)])
def test_unanalysed_policy(policy, expected):
    s = GateSettings(tags=ALL, on_unanalyzed=policy)
    never = decide_table(s, facts(col("X", analysed=False), analysed=None))
    assert never.outcome == expected and never.reasons == ["never analysed"]
    new_column = decide_table(s, facts(col("ID"), col("NEW", analysed=False)))
    assert new_column.outcome == expected and new_column.reasons == ["NEW not analysed yet"]
    missing = decide_table(s, TableFacts(label="STAGING.LEADS", found=False))
    assert missing.outcome == expected and missing.reasons == ["not in SAS Data Governance yet"]
    assert missing.analyze is (policy == "analyze")


def test_an_approval_never_covers_unanalysed_columns():
    table = facts(col("AGE", "private"), col("NEW", analysed=False), approval=Approval("approved", LATER))
    verdict = decide_table(GateSettings(tags=ALL, on_flagged="approved", approval_valid="always"), table)
    assert verdict.outcome == BLOCK


def test_unknown_and_error_policies():
    unknown = TableFacts(label="code", unknown="it runs SAS code")
    assert decide_table(GateSettings(tags=ALL), unknown).outcome == BLOCK
    assert decide_table(GateSettings(tags=ALL, on_unknown="note"), unknown).outcome == NOTE
    error = TableFacts(label="HR.EMP", error="HTTP 503")
    assert decide_table(GateSettings(tags=ALL), error).outcome == BLOCK
    assert decide_table(GateSettings(tags=ALL, on_error="allow"), error).outcome == NOTE


def test_strictest_outcome_wins_across_tables_and_a_note_never_weakens_a_block():
    s = GateSettings(tags=ALL, on_unanalyzed="note")
    decision = decide(s, [facts(col("ID"), label="A"), facts(col("X", analysed=False), label="B"),
                          facts(col("AGE", "private"), label="C")])
    assert [t.outcome for t in decision.tables] == [ALLOW, NOTE, BLOCK]
    assert decision.outcome == BLOCK
    assert decision.reasons == ["B: X not analysed yet", "C: tagged AGE (private)"]


def test_advisory_settings_are_named_at_startup():
    assert advisory_warnings(GateSettings(tags=frozenset())) == []
    assert advisory_warnings(GateSettings(tags=ALL)) == []
    loose = GateSettings(tags=ALL, mode="audit", on_unknown="note", on_unanalyzed="note", on_error="allow",
                         on_flagged="approved", approval_valid="always")
    text = " ".join(advisory_warnings(loose))
    for name in ("MODE=audit", "ON_UNKNOWN=note", "ON_UNANALYZED=note", "ON_ERROR=allow", "APPROVAL_VALID=always"):
        assert name in text


# --- FedSQL ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("select * from Public.HMEQ", [("Public", "HMEQ")]),
        ('select a.x from "Public"."My Table" a join casuser.t2 b on a.id=b.id',
         [("Public", "My Table"), ("casuser", "t2")]),
        ("select * from (select * from Public.A) q, Public.B {options x=1} as b", [("Public", "B"), ("Public", "A")]),
        ("with c as (select * from Public.CARS) select * from c join Public.D on 1=1",
         [("Public", "CARS"), ("Public", "D")]),
        ("select extract(year from d), trim(both ' ' from n) from Public.E", [("Public", "E")]),
        ("select * from Public.F where id in (select id from Public.G)", [("Public", "F"), ("Public", "G")]),
        ("select * from (Public.H join Public.I on 1=1) x, Public.J",
         [("Public", "H"), ("Public", "J"), ("Public", "I")]),
        ("select (select max(v) from Public.Q) from Public.R -- from Public.S\n", [("Public", "Q"), ("Public", "R")]),
        ("select * from public.hmeq where x = 'from z.y'", [("public", "hmeq")]),
        ("select * from cars", [(None, "cars")]),
        ("select 1", []),
    ],
)
def test_fedsql_tables_read(query, expected):
    assert tables_read(query) == expected


@pytest.mark.parametrize(
    "query",
    ["select * from a.b.c", "select foo(1 from x) from public.k", "select * from public.f(1)",
     "select * from (public.a", "select * from"],
)
def test_fedsql_refuses_to_guess(query):
    with pytest.raises(Unreadable):
        tables_read(query)


# --- tool classes ------------------------------------------------------------------


async def _all_tool_names() -> set[str]:
    async def token(ctx):
        return ""

    names: set[str] = set()
    for tiers in ("0-11", "8"):  # Tier 8 registers its tool only when Tier 0 is absent
        mcp = FastMCP("names")
        tools.register_tools(mcp, token, tiers=tiers, read_only=False, apps=False)
        names |= {t.name for t in await mcp.list_tools()}
    return names


async def test_every_tool_has_a_data_flow_class():
    names = await _all_tool_names()
    assert names - set(FLOWS) == set(), "add these tools to governance.flow_registry"
    assert set(FLOWS) - names == set(), "these tools no longer exist"


def test_unclassified_tools_are_unknown_data():
    assert extract("brand_new_tool", {}).unknown


def test_metadata_and_input_tools_read_nothing():
    assert extract("list_castables", {"caslib_name": "HR"}).empty
    assert extract("get_castable_columns", {"caslib_name": "HR", "table_name": "EMP"}).empty
    assert extract("score_data", {"input_data": [{"AGE": 40}]}).empty


def test_cas_tables_from_arguments():
    found = extract("get_castable_data", {"caslib_name": "HR", "table_name": "EMP"})
    assert found.refs == [TableRef("cas", "HR", "EMP", server="cas-shared-default")]
    found = extract("create_ml_project", {"caslib_name": "HR", "table_name": "EMP", "server_id": "cas-x"})
    assert found.refs[0].server == "cas-x"
    assert extract("register_model", {"data_caslib": "HR", "data_table": "TRAIN"}).refs[0].table == "TRAIN"
    assert extract("register_model", {"name": "m"}).empty


def test_compute_tables_and_work():
    found = extract("get_compute_table_data", {"library_name": "SASHELP", "table_name": "CLASS",
                                               "compute_context_name": "ctx"})
    assert found.refs == [TableRef("compute", "SASHELP", "CLASS", context="ctx")]
    assert "WORK table" in extract("get_compute_table_data", {"library_name": "work", "table_name": "T"}).unknown[0]


def test_query_data_reads_its_fedsql():
    cas = extract("query_data", {"query": "select * from HR.EMP join Public.D on 1=1"})
    assert [(r.kind, r.label) for r in cas.refs] == [("cas", "HR.EMP"), ("cas", "Public.D")]
    comp = extract("query_data", {"query": "select * from SASHELP.CLASS", "target": "compute"})
    assert comp.refs[0].kind == "compute"
    assert "has no library" in extract("query_data", {"query": "select * from emp"}).unknown[0]
    assert "can't be read in full" in extract("query_data", {"query": "select * from a.b.c"}).unknown[0]


def test_report_operations_bind_cas_tables():
    ops = [{"addData": {"cas": {"server": "cas-shared-default", "library": "HR", "table": "EMP"}}},
           {"changeData": {"originalData": {"cas": {"library": "HR", "table": "EMP"}},
                           "replacementData": {"cas": {"library": "HR", "table": "EMP_2025"}}}}]
    assert [r.label for r in extract("create_report", {"operations": ops}).refs] == ["HR.EMP", "HR.EMP_2025"]
    assert [r.label for r in extract("apply_report_operations", {"operations": json.dumps(ops)}).refs] == [
        "HR.EMP", "HR.EMP_2025"]


def test_code_and_output_are_unknown_data():
    for tool in ("execute_sas_code", "submit_batch_job", "get_job_log", "download_file", "export_report"):
        assert extract(tool, {}).unknown, tool


# --- catalog lookups -----------------------------------------------------------------

EP = "https://viya.example.com"


class FakeCatalog:
    """Answers the catalog requests the resolver makes, and counts them."""

    def __init__(self, tables: dict[str, dict[str, Any]], status: int = 200) -> None:
        self.tables = tables  # instance id -> {"uri", "analysed", "columns": [...], "review": {...}}
        self.status = status
        self.requests: list[str] = []
        self.posted: list[dict] = []
        self.links: list[dict] = []  # hand-set types: endpoint1Id (column), endpoint2Id (term), creationTimeStamp
        self.terms: dict[str, str] = {}  # term id -> informationPrivacy

    def _resp(self, body: Any, status: int | None = None) -> MagicMock:
        resp = MagicMock(status_code=status or self.status)
        resp.json = MagicMock(return_value=body)
        return resp

    async def get(self, url, params=None, headers=None, timeout=None):
        path = urlsplit(url).path
        flt = (params or {}).get("filter", "")
        self.requests.append(f"{path}?{flt}")
        if self.status != 200:
            return self._resp({})
        if path == "/catalog/instances":
            if flt.startswith("and(eq(definition,'semanticClassifications')"):
                assert (headers or {}).get("Accept-Item", "").endswith("relationship+json")
                return self._resp({"items": [k for k in self.links if f"'{k['endpoint1Id']}'" in flt]})
            if flt.startswith("in(id,"):
                terms = [{"id": i, "attributes": {"informationPrivacy": p}} for i, p in self.terms.items()
                         if f"'{i}'" in flt]
                columns = [c for t in self.tables.values() for c in t["columns"] if f"'{c['id']}'" in flt]
                tables = [iid for iid in self.tables if f"'{iid}'" in flt]
                if tables:
                    return self._search(tables, headers)
                return self._resp({"items": terms + columns})
            tails = re.findall(r"endsWith\(resourceId,'([^']*)'\)", flt)
            return self._search([iid for iid, t in self.tables.items()
                                 if f"'{t['uri']}'" in flt or any(t["uri"].endswith(tail) for tail in tails)], headers)
        if path == "/compute/contexts":
            return self._resp({"items": [{"id": "ctx-1"}]})
        if path.endswith("/history"):
            return self._resp({"items": self.tables[path.split("/")[-2]].get("history", [])})
        iid = path.rsplit("/", 1)[-1]
        if iid.endswith("-note"):
            return self._resp({"attributes": self.tables[iid[:-5]]["review"]})
        return self._resp({}, 404)

    def _search(self, ids: list[str], headers: dict | None) -> MagicMock:
        """Matching tables as search items in their detail form; a forbidden one is only counted."""
        assert (headers or {}).get("Accept-Item", "").endswith("entity.detail+json")
        items = []
        for iid in ids:
            t = self.tables[iid]
            if t.get("forbidden"):
                continue
            rels = [{"definition": "dataSetDataFields", "endpointId": c["id"]} for c in t["columns"]]
            if t.get("review"):
                rels.append({"definition": "dataSetDataSetAnnotations", "endpointId": f"{iid}-note"})
            attrs = {"analysisTimeStamp": t["analysed"], "reviewStatus": t.get("status", "none")}
            items.append({"id": iid, "resourceId": t["uri"], "attributes": attrs, "relationships": rels})
        return self._resp({"count": len(ids), "items": items})

    async def post(self, url, json=None, headers=None, timeout=None):
        self.posted.append(json or {})
        return self._resp({"id": "job-1"}, 201)

    def client(self):
        c = MagicMock()
        c.__aenter__ = AsyncMock(return_value=self)
        c.__aexit__ = AsyncMock(return_value=False)
        return c


def _column(cid: str, name: str, privacy: str | None = None, analysed: bool = True) -> dict:
    attrs: dict[str, Any] = {"analysisTimeStamp": "2026-10-01T00:00:00Z"} if analysed else {}
    if privacy:
        attrs["informationPrivacy"] = privacy.upper()
    return {"id": cid, "name": name, "attributes": attrs,
            "creationTimeStamp": "2026-10-01T00:00:00Z", "modifiedTimeStamp": "2026-10-01T00:00:00Z"}


HR_EMP = {
    "uri": cas_resource_uri("cas-shared-default", "HR", "EMP"),
    "analysed": "2026-10-01T00:00:00Z",
    "columns": [_column("c1", "AGE", "private"), _column("c2", "DEPT")],
    "review": {"reviewStatus": "approved", "reviewTimestamp": "2026-10-05T00:00:00Z", "reviewer": "steward"},
}


@pytest.fixture
def catalog():
    fake = FakeCatalog({"t-emp": HR_EMP})
    with patch("sas_mcp_server.governance.catalog.make_client", side_effect=lambda token: fake.client()):
        yield fake


async def test_resolver_reads_tags_analysis_and_approval(catalog):
    resolver = CatalogResolver(EP)
    [found] = await resolver.facts([TableRef("cas", "hr", "emp", server="cas-shared-default")], "tok", "alice")
    assert found.label == "HR.EMP"
    assert found.instance_id == "t-emp"
    assert found.link == f"{EP}/SASInformationCatalog/details/~fs~catalog~fs~instances~fs~t-emp"
    assert [(c.name, c.privacy, c.analysed) for c in found.columns] == [("AGE", "private", True), ("DEPT", None, True)]
    assert found.approval == Approval("approved", datetime(2026, 10, 5, tzinfo=UTC), "steward")
    # the name was looked up in every case at once, and the columns in one request
    assert any("'/dataTables/dataSources/cas~fs~cas-shared-default~fs~HR/tables/EMP'" in r for r in catalog.requests)
    assert sum(r.startswith("/catalog/instances?in(id,") for r in catalog.requests) == 1


async def test_resolver_caches_per_user_and_never_caches_failures(catalog):
    resolver = CatalogResolver(EP, cache_seconds=60)
    ref = TableRef("cas", "HR", "EMP", server="cas-shared-default")
    await resolver.facts([ref], "tok", "alice")
    n = len(catalog.requests)
    await resolver.facts([ref], "tok", "alice")
    assert len(catalog.requests) == n
    await resolver.facts([ref], "tok", "bob")
    assert len(catalog.requests) > n
    catalog.status = 503
    fresh = CatalogResolver(EP, cache_seconds=60)
    [failed] = await fresh.facts([ref], "tok", "alice")
    assert "HTTP 503" in failed.error
    catalog.status = 200
    [ok] = await fresh.facts([ref], "tok", "alice")
    assert not ok.error


async def test_resolver_prefers_the_tables_own_review_status_with_its_time_from_history(catalog):
    # Set today, the status is the table's own attribute and its history says when;
    # the older annotation's approval no longer counts.
    def entry(at: str, status: str, who: str = "steward") -> dict:
        return {"modifiedTimeStamp": at, "modifiedBy": who, "attributes": {"reviewStatus": status}}

    catalog.tables["t-emp"] = {**HR_EMP, "status": "flagged", "history": [
        entry("2026-12-08T15:04:34Z", "flagged", "gerdaw"), entry("2026-12-08T15:04:30Z", "flagged", "gerdaw"),
        entry("2026-12-08T15:04:21Z", "review"), entry("2026-12-08T15:00:51Z", "approved")]}
    [found] = await CatalogResolver(EP).facts([TableRef("catalog", instance_id="t-emp")], "tok", "alice")
    assert found.approval == Approval("flagged", datetime(2026, 12, 8, 15, 4, 30, tzinfo=UTC), "gerdaw")
    verdict = decide_table(GateSettings(tags=ALL, on_flagged="approved"), found)
    assert verdict.outcome == BLOCK and "review status: flagged" in verdict.reasons[0]
    # A table whose own status is none never asks for its history.
    catalog.tables["t-emp"] = HR_EMP
    catalog.requests.clear()
    [found] = await CatalogResolver(EP).facts([TableRef("catalog", instance_id="t-emp")], "tok", "alice")
    assert found.approval is not None and found.approval.status == "approved"
    assert not any(r.endswith("/history?") for r in catalog.requests)


async def test_resolver_trusts_a_type_set_by_hand_over_the_analysis(catalog):
    # AGE (analysed private) retyped by hand to a term that isn't sensitive, then
    # DEPT (analysed plain) retyped twice; the latest link wins.
    catalog.terms = {"term-none": "notSensitive", "term-cand": "candidate", "term-priv": "PRIVATE"}
    catalog.links = [
        {"endpoint1Id": "c1", "endpoint2Id": "term-none", "creationTimeStamp": "2026-11-02T00:00:00Z"},
        {"endpoint1Id": "c2", "endpoint2Id": "term-priv", "creationTimeStamp": "2026-11-03T00:00:00Z"},
        {"endpoint1Id": "c2", "endpoint2Id": "term-cand", "creationTimeStamp": "2026-11-04T00:00:00Z"},
    ]
    [found] = await CatalogResolver(EP).facts([TableRef("catalog", instance_id="t-emp")], "tok", "alice")
    by_name = {c.name: c for c in found.columns}
    assert by_name["AGE"].privacy is None and by_name["AGE"].assigned == datetime(2026, 11, 2, tzinfo=UTC)
    assert by_name["DEPT"].privacy == "candidate" and by_name["DEPT"].assigned == datetime(2026, 11, 4, tzinfo=UTC)
    # Approved 2026-10-05: DEPT got its tag afterwards, so the approval no longer counts.
    verdict = decide_table(GateSettings(tags=ALL, on_flagged="approved"), found)
    assert verdict.outcome == BLOCK and "DEPT added, changed or retyped" in verdict.reasons[0]
    # Without hand-set links, no term is read.
    catalog.links, catalog.requests[:] = [], []
    await CatalogResolver(EP).facts([TableRef("catalog", instance_id="t-emp")], "tok", "alice")
    assert not any("term-" in r for r in catalog.requests)


async def test_resolver_treats_a_match_hidden_from_the_caller_as_a_catalog_error(catalog):
    # Read on its own, such an entry answers 403; in a search it is counted but left out.
    catalog.tables["t-emp"] = {**HR_EMP, "forbidden": True}
    [found] = await CatalogResolver(EP).facts([TableRef("cas", "HR", "EMP", server="cas-shared-default")],
                                              "tok", "alice")
    assert found.error and "may not read" in found.error
    assert decide_table(GateSettings(tags=ALL), found).outcome == BLOCK


async def test_resolver_reads_only_the_calls_own_context_when_the_catalog_has_it(catalog):
    other = "/dataTables/dataSources/Compute~fs~ctx-9~fs~SASHELP/tables/CARS"
    own = other.replace("ctx-9", "ctx-1")
    catalog.tables = {"t-other": {**HR_EMP, "uri": other}, "t-own": {**HR_EMP, "uri": own}}
    found = await CatalogResolver(EP).facts([TableRef("compute", "SASHELP", "CARS", context="Mine")], "tok", "alice")
    assert [f.instance_id for f in found] == ["t-own"]
    # Only the own entry's columns are read.
    assert sum(r.startswith("/catalog/instances?in(id,") for r in catalog.requests) == 1


async def test_resolver_reports_a_table_the_catalog_does_not_know(catalog):
    [missing] = await CatalogResolver(EP).facts([TableRef("cas", "Public", "NEW", server="cas-shared-default")],
                                                "tok", "alice")
    assert missing.found is False
    assert missing.resource_uri == cas_resource_uri("cas-shared-default", "Public", "NEW")


async def test_resolver_maps_casuser_to_the_callers_caslib(catalog):
    catalog.tables["t-mine"] = {**HR_EMP, "uri": cas_resource_uri("cas-shared-default", "CASUSER(alice)", "T"),
                                "review": None}
    [found] = await CatalogResolver(EP).facts([TableRef("cas", "casuser", "T", server="cas-shared-default")],
                                              "tok", "alice", user_id="alice")
    assert found.instance_id == "t-mine"
    [nobody] = await CatalogResolver(EP).facts([TableRef("cas", "casuser", "T", server="cas-shared-default")],
                                               "tok", "x")
    assert "couldn't identify" in nobody.unknown


async def test_resolver_finds_a_sas_library_table_in_any_context_preferring_its_own(catalog):
    base = {**HR_EMP, "review": None}
    catalog.tables["s-other"] = {**base, "uri": "/dataTables/dataSources/Compute~fs~ctx-9~fs~SASHELP/tables/CLASS"}
    [found] = await CatalogResolver(EP).facts([TableRef("compute", "sashelp", "class", context="My context")],
                                              "tok", "alice")
    assert found.instance_id == "s-other"
    assert found.label == "SASHELP.CLASS"
    catalog.tables["s-own"] = {**base, "uri": "/dataTables/dataSources/Compute~fs~ctx-1~fs~SASHELP/tables/CLASS"}
    found = await CatalogResolver(EP).facts([TableRef("compute", "SASHELP", "CLASS", context="My context")],
                                            "tok", "alice")
    assert [f.instance_id for f in found] == ["s-own"]


async def test_resolver_403_is_an_error_with_a_plain_reason(catalog):
    catalog.status = 403
    [f] = await CatalogResolver(EP).facts([TableRef("catalog", instance_id="t-emp")], "tok", "alice")
    assert "may not read this entry" in f.error


# --- the middleware --------------------------------------------------------------------


class StubResolver:
    def __init__(self, by_label: dict[str, TableFacts]) -> None:
        self.by_label = by_label
        self.calls = 0
        self.analyses: list[str] = []

    async def facts(self, refs, token, user_key, user_id=None):
        self.calls += 1
        return [self.by_label.get(r.label, TableFacts(label=r.label, found=False,
                                                       resource_uri=cas_resource_uri("s", r.library, r.table)))
                for r in refs]

    async def start_analysis(self, token, facts):
        self.analyses.append(facts.label)
        return f"job-{len(self.analyses)}"


@pytest.fixture(autouse=True)
def _no_user_lookup():
    clear_user_cache()
    with patch("sas_mcp_server.governance.middleware.resolve_user_id", AsyncMock(return_value="alice")):
        yield
    clear_user_cache()


def _gated(settings: GateSettings, resolver: StubResolver) -> tuple[FastMCP, list[str]]:
    ran: list[str] = []
    mcp = FastMCP("gate-test")

    @mcp.tool()
    async def get_castable_data(caslib_name: str, table_name: str, ctx: Context) -> dict:
        ran.append(f"{caslib_name}.{table_name}")
        return {"rows": [[1]]}

    @mcp.tool()
    async def list_castables(caslib_name: str, ctx: Context) -> dict:
        ran.append("list")
        return {"tables": []}

    async def token(ctx):
        return "tok"

    mcp.add_middleware(GovernanceMiddleware(settings, token, resolver))  # type: ignore[arg-type]
    return mcp, ran


CLEAN = facts(col("ID"), label="HR.CLEAN")
TAGGED = facts(col("AGE", "private"), label="HR.EMP", link=f"{EP}/x")


async def test_blocked_call_never_reaches_the_tool():
    resolver = StubResolver({"HR.EMP": TAGGED})
    mcp, ran = _gated(GateSettings(tags=ALL), resolver)
    async with Client(mcp) as client:
        result = await client.call_tool("get_castable_data", {"caslib_name": "HR", "table_name": "EMP"},
                                        raise_on_error=False)
    assert result.is_error
    refusal = result.structured_content
    assert refusal["status"] == "refused" and refusal["reason"] == "governance"
    assert refusal["gated_by"] == "MCP_GOVERNANCE_PRIVACY"
    assert refusal["tables"][0]["tagged_columns"] == {"AGE": "private"}
    assert refusal["tables"][0]["catalog_link"] == f"{EP}/x"
    assert "Do not retry" in refusal["message"]
    assert ran == []


async def test_allowed_and_metadata_calls_run():
    resolver = StubResolver({"HR.CLEAN": CLEAN})
    mcp, ran = _gated(GateSettings(tags=ALL), resolver)
    async with Client(mcp) as client:
        ok = await client.call_tool("get_castable_data", {"caslib_name": "HR", "table_name": "CLEAN"})
        await client.call_tool("list_castables", {"caslib_name": "HR"})
    assert ok.data == {"rows": [[1]]}
    assert ran == ["HR.CLEAN", "list"]
    assert resolver.calls == 1  # the listing never asked the catalog


async def test_note_runs_the_tool_and_adds_the_note():
    mcp, ran = _gated(GateSettings(tags=ALL, on_flagged="note"), StubResolver({"HR.EMP": TAGGED}))
    async with Client(mcp) as client:
        result = await client.call_tool("get_castable_data", {"caslib_name": "HR", "table_name": "EMP"})
    assert ran == ["HR.EMP"]
    assert result.structured_content == {"rows": [[1]]}  # the tool's own result is untouched
    texts = [c.text for c in result.content if hasattr(c, "text")]
    assert any(t.startswith("SAS Data Governance note.") and "AGE (private)" in t for t in texts)
    assert result.meta["governance"]["outcome"] == "note"


async def test_audit_mode_logs_and_runs(caplog):
    mcp, ran = _gated(GateSettings(tags=ALL, mode="audit"), StubResolver({"HR.EMP": TAGGED}))
    with caplog.at_level("INFO"):
        async with Client(mcp) as client:
            result = await client.call_tool("get_castable_data", {"caslib_name": "HR", "table_name": "EMP"})
    assert not result.is_error and ran == ["HR.EMP"]
    assert "governance (audit): block get_castable_data (user: alice) HR.EMP: tagged AGE (private)" in caplog.text


async def test_analyze_starts_one_analysis_per_table_within_the_limit():
    resolver = StubResolver({})
    mcp, ran = _gated(GateSettings(tags=ALL, on_unanalyzed="analyze", analyze_limit=1), resolver)
    async with Client(mcp) as client:
        first = await client.call_tool("get_castable_data", {"caslib_name": "S", "table_name": "NEW"},
                                       raise_on_error=False)
        again = await client.call_tool("get_castable_data", {"caslib_name": "S", "table_name": "NEW"},
                                       raise_on_error=False)
        other = await client.call_tool("get_castable_data", {"caslib_name": "S", "table_name": "OTHER"},
                                       raise_on_error=False)
    assert ran == []
    assert first.structured_content["analyses"] == [{"table": "S.NEW", "status": "started", "job_id": "job-1"}]
    assert "started the analysis" in first.structured_content["message"]
    assert again.structured_content["analyses"][0]["status"] == "running"
    assert other.structured_content["analyses"][0]["status"] == "not_started"
    assert "MCP_GOVERNANCE_ANALYZE_LIMIT" in other.structured_content["analyses"][0]["message"]
    assert resolver.analyses == ["S.NEW"]


def test_install_is_a_no_op_without_tags():
    mcp = FastMCP("off")
    assert install_governance(mcp, AsyncMock(), GateSettings(tags=frozenset())) is None
    gate = install_governance(mcp, AsyncMock(), GateSettings(tags=ALL))
    assert isinstance(gate, GovernanceMiddleware)


def test_settings_are_checked_at_startup(monkeypatch):
    import importlib
    import sys

    from sas_mcp_server.exceptions import ConfigError

    config = sys.modules["sas_mcp_server.config"]
    try:
        for name, value in [("MCP_GOVERNANCE_PRIVACY", "private,secret"), ("MCP_GOVERNANCE_MODE", "loud"),
                            ("MCP_GOVERNANCE_CACHE_SECONDS", "-1"), ("MCP_GOVERNANCE_ANALYZE_LIMIT", "many")]:
            monkeypatch.setenv(name, value)
            with patch("dotenv.load_dotenv"), pytest.raises(ConfigError, match=name):
                importlib.reload(config)
            monkeypatch.delenv(name)
        monkeypatch.setenv("MCP_GOVERNANCE_PRIVACY", " Candidate , private ")
        monkeypatch.setenv("MCP_GOVERNANCE_APPROVED_STATUS", " Certified, approved ,certified,")
        with patch("dotenv.load_dotenv"):
            importlib.reload(config)
        assert config.MCP_GOVERNANCE_PRIVACY == "private,candidate"
        assert config.MCP_GOVERNANCE_APPROVED_STATUS == "certified,approved"
    finally:
        monkeypatch.undo()
        with patch("dotenv.load_dotenv"):
            importlib.reload(config)

