# Copyright © 2025, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""
Payload assertion tests for all MCP tools.

Each test calls a tool through the MCP protocol and verifies the exact HTTP
request that would be sent to Viya — URL path, method, body structure, query
params, and headers.  These tests use a mock httpx client (no network calls).
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastmcp import Client

from conftest import _make_mock_response
from sas_mcp_server.helpers import auto_ml_helpers

EXPECTED_TOOLS = [
    "execute_sas_code",
    "list_cas_servers",
    "list_caslibs",
    "list_castables",
    "list_source_tables",
    "get_castable_info",
    "get_castable_columns",
    "get_castable_data",
    "query_data",
    "upload_data",
    "upload_inline_data",
    "promote_table_to_memory",
    "list_files",
    "upload_file",
    "download_file",
    "find_folder",
    "list_reports",
    "get_report",
    "export_report",
    "describe_report_objects",
    "create_report",
    "apply_report_operations",
    "get_report_outline",
    "copy_report",
    "delete_report",
    "submit_batch_job",
    "get_job_status",
    "list_jobs",
    "cancel_job",
    "get_job_log",
    "list_ml_projects",
    "create_ml_project",
    "register_ml_champion_model",
    "run_ml_project",
    "list_registered_models",
    "list_mas_modules",
    "score_data",
    "create_business_ruleset",
    "update_business_ruleset",
    "get_business_ruleset",
    "list_business_rulesets",
    "delete_business_ruleset",
    "lock_business_ruleset_revision",
    "list_business_ruleset_revisions",
    "create_business_rule",
    "update_business_rule",
    "get_business_rule",
    "list_business_rules",
    "delete_business_rule",
    "create_decision_flow",
    "update_decision_flow",
    "get_decision_flow",
    "list_decision_flows",
    "delete_decision_flow",
    "get_decision_flow_code",
    "lock_decision_flow_revision",
    "list_decision_flow_revisions",
    "get_decision_flow_revision",
    "publish_decision_flow",
    "get_mas_module_step_signature",
    "list_compute_contexts",
    "list_compute_libraries",
    "list_compute_tables",
    "list_compute_columns",
    "reset_compute_session",
    "catalog_search",
    "catalog_search_helper",
    "catalog_find_instance",
    "catalog_list_agents",
    "catalog_run_agent",
    "catalog_get_agent_history",
    "catalog_run_adhoc_analysis",
    "catalog_get_adhoc_analysis",
    "catalog_download_table_profile",
]


# -----------------------------------------------------------------------
# Schema validation
# -----------------------------------------------------------------------


async def test_all_tools_registered(mcp_server_with_mock_client):
    mcp, _ = mcp_server_with_mock_client
    async with Client(mcp) as client:
        tools = await client.list_tools()
        names = {t.name for t in tools}
        for expected in EXPECTED_TOOLS:
            assert expected in names, f"Tool '{expected}' not registered"


async def test_tool_schemas(mcp_server_with_mock_client):
    mcp, _ = mcp_server_with_mock_client
    async with Client(mcp) as client:
        tools = await client.list_tools()
        tool_map = {t.name: t for t in tools}

        create_ml = tool_map["create_ml_project"]
        props = create_ml.input_schema["properties"]
        assert "project_name" in props
        assert "caslib_name" in props
        assert "table_name" in props
        assert "server_id" in props
        assert "target_variable" in props
        assert "prediction_type" in props
        assert "target_event_level" in props
        assert "auto_run" in props
        required = create_ml.input_schema.get("required", [])
        assert "project_name" in required
        assert "caslib_name" in required
        assert "table_name" in required
        assert "target_variable" in required

        score = tool_map["score_data"]
        props = score.input_schema["properties"]
        assert "module_id" in props
        assert "step_id" in props
        assert "input_data" in props

        submit = tool_map["submit_batch_job"]
        props = submit.input_schema["properties"]
        assert "sas_code" in props
        assert "job_name" in props

        register_champion = tool_map["register_ml_champion_model"]
        props = register_champion.input_schema["properties"]
        assert "project_id" in props
        required = register_champion.input_schema.get("required", [])
        assert "project_id" in required

        list_publishing = tool_map["list_publishing_destinations"]
        props = list_publishing.input_schema["properties"]
        assert "limit" in props
        assert "start" in props
        assert "filter_name" in props

        publish_champion = tool_map["publish_ml_champion_model"]
        props = publish_champion.input_schema["properties"]
        assert "project_id" in props
        assert "destination_name" in props
        required = publish_champion.input_schema.get("required", [])
        assert "project_id" in required
        # Optional since MCP_DEFAULT_PUBLISH_DESTINATION supplies the default.
        assert "destination_name" not in required


# -----------------------------------------------------------------------
# Tier 1 — Data Discovery (CAS Management)
# -----------------------------------------------------------------------


async def test_list_cas_servers_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_cas_servers", {})

    url = mock_client.get.call_args[0][0]
    assert url.endswith("/casManagement/servers")
    params = mock_client.get.call_args[1]["params"]
    assert "start" in params
    assert "limit" in params


async def test_list_caslibs_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_caslibs", {"server_id": "cas-shared-default"})

    url = mock_client.get.call_args[0][0]
    assert "/casManagement/servers/cas-shared-default/caslibs" in url
    params = mock_client.get.call_args[1]["params"]
    assert params["limit"] == 50


async def test_list_castables_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool(
            "list_castables",
            {"server_id": "cas1", "caslib_name": "Public", "limit": 10},
        )

    url = mock_client.get.call_args[0][0]
    assert "/casManagement/servers/cas1/caslibs/Public/tables" in url
    params = mock_client.get.call_args[1]["params"]
    assert params["limit"] == 10


async def test_caslib_read_409_points_at_the_data_source_not_permissions(
    mcp_server_with_mock_client,
):
    """A 409 listing a caslib's tables must say it is the data source, not access rights.

    casManagement answers a caslib read with 409 when CAS cannot connect to the
    library's underlying data source. Verified against two database caslibs on
    one deployment -- postgres ("password authentication failed") and Oracle
    ("ORA-00257: archiver error") -- both arriving as this same 409. The status
    on its own reads as an authorization problem, so the reporter of #56 checked
    caslib permissions, found them fine, and was left with nowhere to go.
    """
    mcp, mock_client = mcp_server_with_mock_client
    url = "https://viya.example.com/casManagement/servers/cas1/caslibs/ALMReporting/tables"
    mock_client.get.return_value = httpx.Response(
        409,
        request=httpx.Request("GET", url),
        content=json.dumps(
            {
                "errorCode": 310002,
                "message": (
                    "Function failed. The connection to the data source driver failed."
                ),
            }
        ).encode(),
        headers={"Content-Type": "application/vnd.sas.error+json"},
    )

    async with Client(mcp) as client:
        with pytest.raises(Exception) as excinfo:
            await client.call_tool(
                "list_castables",
                {"server_id": "cas1", "caslib_name": "ALMReporting"},
            )

    text = str(excinfo.value)
    # Viya's own reason still comes through -- the hint adds to it, never replaces it.
    assert "connection to the data source driver failed" in text
    assert "not a Viya authorization failure" in text
    assert "ALMReporting" in text
    # The one concrete next step: prove it independently of MCP.
    assert "directly in SAS Viya" in text


async def test_list_source_tables_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool(
            "list_source_tables",
            {"server_id": "cas1", "caslib_name": "Public", "limit": 10},
        )

    url = mock_client.get.call_args[0][0]
    assert "/casManagement/servers/cas1/caslibs/Public/tables" in url
    params = mock_client.get.call_args[1]["params"]
    assert params["state"] == "unloaded"
    assert params["limit"] == 10


async def test_get_castable_info_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool(
            "get_castable_info",
            {"server_id": "cas1", "caslib_name": "Public", "table_name": "HMEQ"},
        )

    url = mock_client.get.call_args[0][0]
    assert "/casManagement/servers/cas1/caslibs/Public/tables/HMEQ" in url
    headers = mock_client.get.call_args[1]["headers"]
    assert headers["Accept"] == "application/json"


async def test_get_castable_columns_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool(
            "get_castable_columns",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "HMEQ",
                "limit": 100,
            },
        )

    url = mock_client.get.call_args[0][0]
    assert "/casManagement/servers/cas1/caslibs/Public/tables/HMEQ/columns" in url
    params = mock_client.get.call_args[1]["params"]
    assert params["limit"] == 100


async def test_get_castable_data_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client

    col_resp = _make_mock_response(
        {
            "items": [
                {"name": "x", "type": "double", "index": 0},
                {"name": "y", "type": "double", "index": 1},
            ],
            "count": 2,
        }
    )
    row_resp = _make_mock_response(
        {
            "items": [{"cells": ["1", "2"]}, {"cells": ["3", "4"]}],
            "count": 2,
        }
    )

    original_get = mock_client.get.return_value

    def route_get(url, **kwargs):
        if "/dataTables/dataSources/" in url and "/columns" in url:
            return col_resp
        if "/rowSets/tables/" in url and "/rows" in url:
            return row_resp
        return original_get

    mock_client.get.side_effect = route_get

    async with Client(mcp) as client:
        result = await client.call_tool(
            "get_castable_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "HMEQ",
                "limit": 5,
                "start": 10,
            },
        )

    mock_client.get.side_effect = None
    mock_client.get.return_value = original_get

    calls = mock_client.get.call_args_list
    col_call = next(c for c in calls if "/dataTables/dataSources/" in c[0][0])
    row_call = next(c for c in calls if "/rowSets/tables/" in c[0][0])

    assert "/dataTables/dataSources/cas~fs~cas1~fs~Public/tables/HMEQ/columns" in col_call[0][0]
    assert col_call[1]["params"]["limit"] == 100

    assert "/rowSets/tables/cas~fs~cas1~fs~Public~fs~HMEQ/rows" in row_call[0][0]
    assert row_call[1]["params"] == {"start": 10, "limit": 5}

    assert result.data["columns"] == ["x", "y"]
    assert result.data["rows"] == [{"x": "1", "y": "2"}, {"x": "3", "y": "4"}]


# -----------------------------------------------------------------------
# Tier 2 — Data Operations & Files
# -----------------------------------------------------------------------


async def test_upload_inline_data_request(mcp_server_with_mock_client):
    """upload_inline_data builds the same CAS multipart upload from an inline string."""
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.post.return_value = _make_mock_response(
        {
            "name": "MY_TABLE",
            "rowCount": 2,
            "columnCount": 2,
            "caslibName": "Public",
            "scope": "global",
        },
        status_code=200,
    )
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_inline_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "MY_TABLE",
                "data": "a,b\n1,2\n3,4",
            },
        )

    url = mock_client.post.call_args[0][0]
    assert "/casManagement/servers/cas1/caslibs/Public/tables" in url
    kwargs = mock_client.post.call_args[1]
    assert kwargs["data"]["tableName"] == "MY_TABLE"
    assert kwargs["data"]["format"] == "csv"
    assert kwargs["data"]["containsHeaderRow"] == "true"
    assert "file" in kwargs["files"]
    file_tuple = kwargs["files"]["file"]
    assert file_tuple[0] == "data.csv"
    assert file_tuple[2] == "text/csv"
    assert result.data["status"] == "success"
    assert result.data["source"] == "inline"
    assert result.data["rows_uploaded"] == 2


async def test_upload_inline_data_tsv_and_binary_guard(mcp_server_with_mock_client):
    """upload_inline_data tsv -> tab delimiter; binary formats are refused (use upload_data)."""
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.post.return_value = _make_mock_response({"name": "T", "rowCount": 1, "columnCount": 2}, status_code=200)
    async with Client(mcp) as client:
        tsv = await client.call_tool(
            "upload_inline_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "T",
                "data": "a\tb\n1\t2",
                "data_format": "tsv",
            },
        )
        binary = await client.call_tool(
            "upload_inline_data",
            {"server_id": "cas1", "caslib_name": "Public", "table_name": "T", "data": "x", "data_format": "xlsx"},
        )
    assert tsv.data["data_format"] == "tsv"
    assert mock_client.post.call_args[1]["data"]["delimiter"] == "\t"
    assert binary.data["status"] == "text_only"


async def test_promote_table_to_memory_request(mcp_server_with_mock_client):
    """Unloaded table: idempotency GET, then PUT state=loaded&scope=global."""
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"name": "MY_TABLE", "state": "unloaded"})
    put_state = _make_mock_response(status_code=200)
    put_state.text = "loaded"
    mock_client.put.return_value = put_state
    async with Client(mcp) as client:
        result = await client.call_tool(
            "promote_table_to_memory",
            {"server_id": "cas1", "caslib_name": "Public", "table_name": "MY_TABLE"},
        )

    get_url = mock_client.get.call_args[0][0]
    assert "/casManagement/servers/cas1/caslibs/Public/tables/MY_TABLE" in get_url
    put_url = mock_client.put.call_args[0][0]
    assert put_url.endswith("/casManagement/servers/cas1/caslibs/Public/tables/MY_TABLE/state")
    assert mock_client.put.call_args[1]["params"] == {
        "value": "loaded",
        "scope": "global",
    }
    assert result.data["status"] == "promoted"
    assert result.data["scope"] == "global"


async def test_list_files_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_files", {"limit": 25})

    url = mock_client.get.call_args[0][0]
    assert "/files/files" in url
    params = mock_client.get.call_args[1]["params"]
    assert params["limit"] == 25


async def test_list_files_with_filter_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_files", {"filter_name": "report"})

    params = mock_client.get.call_args[1]["params"]
    assert params["filter"] == "contains(name,'report')"


async def test_upload_file_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool(
            "upload_file",
            {
                "file_name": "test.sas",
                "content": "data test; run;",
                "content_type": "application/x-sas",
            },
        )

    url = mock_client.post.call_args[0][0]
    assert url.endswith("/files/files")
    kwargs = mock_client.post.call_args[1]
    assert kwargs["content"] == b"data test; run;"
    assert kwargs["headers"]["Content-Type"] == "application/x-sas"
    assert 'filename="test.sas"' in kwargs["headers"]["Content-Disposition"]
    assert kwargs["headers"]["Accept"] == "application/json"


async def test_upload_file_into_folder_from_file_path(mcp_server_with_mock_client, tmp_path):
    """file_path: binary bytes are read server-side and filed under parentFolderUri."""
    mcp, mock_client = mcp_server_with_mock_client
    blob = tmp_path / "book.xlsx"
    payload = b"PK\x03\x04binary-workbook-bytes"
    blob.write_bytes(payload)
    async with Client(mcp) as client:
        await client.call_tool(
            "upload_file",
            {
                "file_name": "book.xlsx",
                "file_path": str(blob),
                "parent_folder_uri": "/folders/folders/f-123",
                "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            },
        )

    url = mock_client.post.call_args[0][0]
    assert url.endswith("/files/files")
    kwargs = mock_client.post.call_args[1]
    assert kwargs["params"] == {"parentFolderUri": "/folders/folders/f-123"}
    assert kwargs["content"] == payload
    assert kwargs["headers"]["Content-Type"].startswith("application/vnd.openxmlformats")
    assert 'filename="book.xlsx"' in kwargs["headers"]["Content-Disposition"]


async def test_upload_file_unknown_extension_defaults_to_octet_stream(
    mcp_server_with_mock_client, tmp_path
):
    """Without content_type, an unguessable extension falls back to octet-stream."""
    mcp, mock_client = mcp_server_with_mock_client
    blob = tmp_path / "payload.viyabin"
    blob.write_bytes(b"\x00\x01\x02")
    async with Client(mcp) as client:
        await client.call_tool(
            "upload_file", {"file_name": "payload.viyabin", "file_path": str(blob)}
        )

    kwargs = mock_client.post.call_args[1]
    assert kwargs["headers"]["Content-Type"] == "application/octet-stream"
    assert kwargs["params"] is None


async def test_upload_file_requires_exactly_one_source(mcp_server_with_mock_client):
    """Zero or multiple content sources is rejected before any Viya call."""
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        none = await client.call_tool("upload_file", {"file_name": "x.txt"})
        both = await client.call_tool(
            "upload_file",
            {"file_name": "x.txt", "content": "hi", "file_path": "/tmp/x.txt"},
        )
    assert none.data["status"] == "invalid_source"
    assert both.data["status"] == "invalid_source"
    assert set(both.data["provided"]) == {"content", "file_path"}
    mock_client.post.assert_not_called()


async def test_upload_file_local_read_respects_gate(
    mcp_server_with_mock_client, tmp_path, monkeypatch
):
    """ALLOW_LOCAL_FILE_UPLOAD=false blocks server-side reads for upload_file too."""
    mcp, mock_client = mcp_server_with_mock_client
    blob = tmp_path / "x.txt"
    blob.write_text("hello")
    monkeypatch.setenv("ALLOW_LOCAL_FILE_UPLOAD", "false")
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_file", {"file_name": "x.txt", "file_path": str(blob)}
        )
    assert result.data["status"] == "file_upload_disabled"
    mock_client.post.assert_not_called()


async def test_download_file_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.text = "file content here"
    async with Client(mcp) as client:
        await client.call_tool("download_file", {"file_id": "abc-123"})

    url = mock_client.get.call_args[0][0]
    assert "/files/files/abc-123/content" in url


# -----------------------------------------------------------------------
# Tier 3 — Reports & Visualization
# -----------------------------------------------------------------------


async def test_list_reports_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_reports", {"limit": 10})

    url = mock_client.get.call_args[0][0]
    assert "/reports/reports" in url
    params = mock_client.get.call_args[1]["params"]
    assert params["limit"] == 10


async def test_list_reports_with_filter_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_reports", {"filter_name": "sales"})

    params = mock_client.get.call_args[1]["params"]
    assert params["filter"] == "contains(name,'sales')"


async def test_get_report_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("get_report", {"report_id": "rpt-456"})

    url = mock_client.get.call_args[0][0]
    assert "/reports/reports/rpt-456" in url


def _binary_export_response(content: bytes, content_type: str):
    resp = _make_mock_response()
    resp.content = content
    resp.headers = {"content-type": content_type}
    return resp


async def test_export_report_package_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _binary_export_response(b"PK\x03\x04zip-bytes", "application/zip")
    async with Client(mcp) as client:
        await client.call_tool(
            "export_report",
            {
                "report_id": "abc123",
                "export_format": "package",
                "report_objects": ["ve123", "ve456"],
            },
        )

    url = mock_client.get.call_args[0][0]
    assert url.endswith("/visualAnalytics/reports/abc123/package")
    params = mock_client.get.call_args[1]["params"]
    assert params["reportObjects"] == "ve123,ve456"
    assert mock_client.get.call_args[1]["headers"]["Accept"] == "application/zip"


async def test_export_report_pdf_passes_options(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _binary_export_response(b"%PDF-1.7", "application/pdf")
    async with Client(mcp) as client:
        await client.call_tool(
            "export_report",
            {
                "report_id": "rep1",
                "export_format": "pdf",
                "options": {"orientation": "landscape"},
            },
        )

    url = mock_client.get.call_args[0][0]
    assert url.endswith("/visualAnalytics/reports/rep1/pdf")
    params = mock_client.get.call_args[1]["params"]
    assert params["orientation"] == "landscape"
    assert mock_client.get.call_args[1]["headers"]["Accept"] == "application/pdf"


async def test_export_report_png_requires_size_param(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _binary_export_response(b"\x89PNG\r\n", "image/png")
    async with Client(mcp) as client:
        await client.call_tool(
            "export_report",
            {
                "report_id": "rep1",
                "export_format": "png",
                "report_objects": ["ve1"],
                "image_size": "800px,600px",
            },
        )

    url = mock_client.get.call_args[0][0]
    assert url.endswith("/visualAnalytics/reports/rep1/png")
    params = mock_client.get.call_args[1]["params"]
    assert params["reportObject"] == "ve1"
    assert params["size"] == "800px,600px"


async def test_export_report_csv_returns_text(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    csv_resp = _make_mock_response(text="a,b\n1,2\n")
    csv_resp.headers = {"content-type": "text/csv"}
    mock_client.get.return_value = csv_resp
    async with Client(mcp) as client:
        result = await client.call_tool(
            "export_report",
            {"report_id": "rep1", "export_format": "csv", "report_objects": ["ve1"]},
        )

    url = mock_client.get.call_args[0][0]
    assert url.endswith("/visualAnalytics/reports/rep1/csv")
    assert mock_client.get.call_args[1]["params"]["reportObject"] == "ve1"
    assert "a,b" in result.content[0].text


async def test_export_report_csv_requires_object(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = await client.call_tool("export_report", {"report_id": "rep1", "export_format": "csv"})

    assert result.data["status"] == "invalid_request"
    mock_client.get.assert_not_called()


async def test_export_report_data_rejects_multiple_objects(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = await client.call_tool(
            "export_report",
            {
                "report_id": "rep1",
                "export_format": "xlsx",
                "report_objects": ["ve1", "ve2"],
            },
        )

    assert result.data["status"] == "invalid_request"
    mock_client.get.assert_not_called()


async def test_export_report_http_error_is_structured(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    err_resp = _make_mock_response(status_code=500)
    err_resp.content = b""
    err_resp.text = ""
    err_resp.headers = {"content-type": "text/plain"}
    mock_client.get.return_value = err_resp
    async with Client(mcp) as client:
        result = await client.call_tool(
            "export_report",
            {"report_id": "rep1", "export_format": "csv", "report_objects": ["ve1"]},
        )

    assert result.data["status"] == "export_failed"
    assert result.data["http_status"] == 500


async def test_export_report_unsupported_format(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = await client.call_tool("export_report", {"report_id": "rep1", "export_format": "docx"})

    assert result.data["status"] == "unsupported_format"
    assert "package" in result.data["supported"]
    mock_client.get.assert_not_called()


# -----------------------------------------------------------------------
# Tier 3 — Report Authoring (create / apply operations / describe)
# -----------------------------------------------------------------------


async def test_describe_report_objects_index(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (await client.call_tool("describe_report_objects", {})).data

    assert "operations" in result
    op_keys = {op["key"] for op in result["operations"]}
    assert {"addData", "addObject", "addPage", "setParameterValue"} <= op_keys
    schema_keys = {o["schema_key"] for o in result["objects"]}
    assert "barChart" in schema_keys and "geoRegion" in schema_keys
    # Pure local catalog read — no HTTP.
    mock_client.get.assert_not_called()


async def test_describe_report_objects_detail(mcp_server_with_mock_client):
    mcp, _ = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (await client.call_tool("describe_report_objects", {"object_type": "bubblePlot"})).data

    assert result["schema_key"] == "bubblePlot"
    role_names = {r["name"] for r in result["data_roles"]}
    assert {"xAxis", "yAxis", "size"} <= role_names
    assert result["commonly_required"] == ["xAxis", "yAxis", "size"]
    assert "addObject" in result["example"]


async def test_describe_report_objects_not_addable(mcp_server_with_mock_client):
    mcp, _ = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (await client.call_tool("describe_report_objects", {"object_type": "decisionTree"})).data

    assert result["status"] == "not_addable"
    assert result["nearest"] == "gradientBoosting"


async def test_create_report_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (await client.call_tool("create_report", {"name": "Cars Dashboard"})).data

    url = mock_client.post.call_args[0][0]
    assert url.endswith("/visualAnalytics/reports")
    body = json.loads(mock_client.post.call_args[1]["content"])
    assert body["resultReportName"] == "Cars Dashboard"
    assert body["resultNameConflict"] == "rename"
    assert result["status"] == "created"
    assert result["id"] == "test-id"


async def test_create_report_one_shot_operations(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool(
            "create_report",
            {
                "name": "Cars",
                "folder": "/folders/folders/abc",
                "operations": [
                    {"addData": {"cas": {"server": "cas-shared-default", "library": "Public", "table": "CARS"}}}
                ],
            },
        )

    body = json.loads(mock_client.post.call_args[1]["content"])
    assert body["resultFolder"] == "/folders/folders/abc"
    assert body["operations"][0]["addData"]["cas"]["table"] == "CARS"


async def test_create_report_invalid_conflict(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (await client.call_tool("create_report", {"name": "X", "on_conflict": "merge"})).data

    assert result["status"] == "invalid_request"
    mock_client.post.assert_not_called()


async def test_apply_report_operations_dry_run_normalizes(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {
                    "report_id": "r1",
                    "dry_run": True,
                    "operations": [
                        {
                            "addObject": {
                                "object": {"barChart": {"dataSource": "CARS",
                                                        "dataRoles": {"category": "Origin", "measures": "MSRP"}}},
                                "placement": {"page": {"target": "P1"}},
                            }
                        }
                    ],
                },
            )
        ).data

    assert result["status"] == "valid"
    # A bare column string is normalised to a list for the array-valued role.
    roles = result["normalized_operations"][0]["addObject"]["object"]["barChart"]["dataRoles"]
    assert roles["measures"] == ["MSRP"]
    mock_client.put.assert_not_called()


async def test_apply_report_operations_commit_etag(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"rpt-etag"'}
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {
                    "report_id": "abc123",
                    "operations": [
                        {"addPage": {"pageName": "Overview"}},
                        {
                            "addObject": {
                                "object": {"barChart": {"dataSource": "CARS",
                                                        "dataRoles": {"category": "Origin", "measures": ["MSRP"]}}},
                                "placement": {"page": {"target": "Overview"}},
                            }
                        },
                    ],
                },
            )
        ).data

    # ETag is read from the Reports service, the operations PUT to Visual Analytics.
    assert "/reports/reports/abc123" in mock_client.get.call_args[0][0]
    put_url = mock_client.put.call_args[0][0]
    assert put_url.endswith("/visualAnalytics/reports/abc123")
    assert mock_client.put.call_args[1]["headers"]["If-Match"] == '"rpt-etag"'
    sent = json.loads(mock_client.put.call_args[1]["content"])
    assert sent["operations"][0]["addPage"]["pageName"] == "Overview"
    assert result["status"] == "applied"
    assert result["created"]["pages"][0]["label"] == "Overview"
    assert "barChart" in {o["type"] for o in result["created"]["objects"]}


async def test_apply_report_operations_412_retry(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"e1"'}
    resp_412 = _make_mock_response(status_code=412)
    resp_412.content = b""
    resp_ok = _make_mock_response({"ok": True}, status_code=200)
    mock_client.put.side_effect = [resp_412, resp_ok]
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {"report_id": "abc", "operations": [{"addPage": {"pageName": "P"}}]},
            )
        ).data

    assert result["status"] == "applied"
    assert mock_client.put.call_count == 2  # re-read + retry once on the stale ETag


async def test_apply_report_operations_http_error_is_structured(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"e1"'}
    err = _make_mock_response(status_code=400)
    err.content = b""
    err.text = ""
    mock_client.put.return_value = err
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {"report_id": "abc", "operations": [{"addPage": {"pageName": "P"}}]},
            )
        ).data

    assert result["status"] == "apply_failed"
    assert result["http_status"] == 400


async def test_apply_report_operations_attaches_warnings(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"e1"'}
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {
                    "report_id": "abc",
                    "operations": [
                        {
                            "addObject": {
                                "object": {
                                    "keyValue": {"dataSource": "CARS", "dataRoles": {"latticeCategory": "Origin"}}
                                },
                                "placement": {"page": {"target": "P"}},
                            }
                        }
                    ],
                },
            )
        ).data

    # keyValue usually needs a measure; the applied result carries the soft warning.
    assert result["status"] == "applied"
    assert any("measure" in w for w in result.get("warnings", []))


async def test_apply_report_operations_invalid_object_skips_http(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {
                    "report_id": "r1",
                    "operations": [{"addObject": {"object": {"decisionTree": {"dataSource": "CARS"}}}}],
                },
            )
        ).data

    assert result["status"] == "not_addable"
    assert result["nearest"] == "gradientBoosting"
    mock_client.put.assert_not_called()


async def test_apply_report_operations_page_title_expands(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"e1"'}
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {
                    "report_id": "abc",
                    "operations": [{"addPage": {"pageName": "Overview", "title": "Sales Overview"}}],
                },
            )
        ).data

    sent = json.loads(mock_client.put.call_args[1]["content"])
    # The page title became a body text band appended after the addPage —
    # never a header object (VA's page header is controls-only).
    assert len(sent["operations"]) == 2
    text = sent["operations"][1]["addObject"]
    assert text["object"]["text"]["options"]["content"] == "Sales Overview"
    assert text["placement"]["page"]["context"] == "body"
    assert text["placement"]["page"]["position"] == "start"
    assert result["status"] == "applied"


async def test_apply_report_operations_relative_placement(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"e1"'}
    op = {
        "addObject": {
            "object": {"barChart": {"dataSource": "CARS", "dataRoles": {"category": "Origin", "measures": ["MSRP"]}}},
            "placement": {"relativeToObject": {"target": "kv1", "position": "right"}},
        }
    }
    async with Client(mcp) as client:
        result = (await client.call_tool("apply_report_operations", {"report_id": "abc", "operations": [op]})).data

    assert result["status"] == "applied"
    sent = json.loads(mock_client.put.call_args[1]["content"])
    assert sent["operations"][0]["addObject"]["placement"]["relativeToObject"]["position"] == "right"


async def test_apply_report_operations_invalid_placement_skips_http(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    op = {
        "addObject": {
            "object": {"barChart": {"dataSource": "CARS", "dataRoles": {"category": "Origin"}}},
            "placement": {"relativeToObject": {"target": "kv1", "position": "below"}},
        }
    }
    async with Client(mcp) as client:
        result = (await client.call_tool("apply_report_operations", {"report_id": "abc", "operations": [op]})).data

    assert result["status"] == "invalid_placement"
    assert "bottom" in result["valid_values"]
    mock_client.put.assert_not_called()


async def test_apply_report_operations_save_as(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"e1"'}
    save_as_resp = _make_mock_response(
        {
            "resultReportId": "new-42",
            "resultReportName": "From Template (2)",
            "operations": [{"name": "vi8", "label": "SaveAsPage", "status": "Success"}],
        },
        status_code=201,
    )
    save_as_resp.content = b"x"
    mock_client.put.return_value = save_as_resp
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {
                    "report_id": "src-1",
                    "operations": [{"addPage": {"pageName": "SaveAsPage"}}],
                    "save_as": True,
                    "result_report_name": "From Template",
                },
            )
        ).data

    body = json.loads(mock_client.put.call_args[1]["content"])
    assert body["resultReportName"] == "From Template"
    assert body["resultNameConflict"] == "rename"
    # Save-as still uses the SOURCE report's ETag handshake.
    assert mock_client.put.call_args[1]["headers"]["If-Match"] == '"e1"'
    assert result["status"] == "applied"
    assert result["mode"] == "save_as"
    assert result["saved_as"]["id"] == "new-42"
    assert result["saved_as"]["name"] == "From Template (2)"
    assert result["saved_as"]["open_url"].endswith("/reports/reports/new-42")
    assert result["created"]["pages"][0]["name"] == "vi8"


async def test_apply_report_operations_accepts_stringified_list(mcp_server_with_mock_client):
    """Some clients (observed live) send list params as JSON-encoded strings —
    the tool coerces them instead of failing pydantic validation."""
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"e1"'}
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {"report_id": "abc", "operations": '[{"addPage": {"pageName": "P"}}]'},
            )
        ).data

    assert result["status"] == "applied"
    sent = json.loads(mock_client.put.call_args[1]["content"])
    assert sent["operations"][0]["addPage"]["pageName"] == "P"


async def test_export_report_accepts_stringified_and_bare_report_objects(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    csv_resp = _make_mock_response(status_code=200)
    csv_resp.content = b"a,b"
    csv_resp.text = "a,b"
    csv_resp.headers = {"content-type": "text/csv"}
    mock_client.get.return_value = csv_resp
    async with Client(mcp) as client:
        # JSON-encoded list
        r1 = await client.call_tool(
            "export_report",
            {"report_id": "rep1", "export_format": "csv", "report_objects": '["Overview"]'},
        )
        # bare string -> one-element list
        r2 = await client.call_tool(
            "export_report",
            {"report_id": "rep1", "export_format": "csv", "report_objects": "Overview"},
        )
    assert r1.content and r2.content
    assert mock_client.get.call_count == 2


def test_coerce_helpers_edge_cases():
    from sas_mcp_server.tools._common import coerce_json_list, coerce_str_or_json_list

    # A label that merely LOOKS like JSON is a label, not an error.
    assert coerce_str_or_json_list("[Draft] Overview") == ["[Draft] Overview"]
    # A double-encoded scalar unwraps once.
    assert coerce_str_or_json_list('"Overview"') == ["Overview"]
    assert coerce_str_or_json_list('["A", "B"]') == ["A", "B"]
    assert coerce_str_or_json_list("Overview") == ["Overview"]
    assert coerce_str_or_json_list(["A"]) == ["A"]
    assert coerce_json_list('[{"a": 1}]') == [{"a": 1}]
    with pytest.raises(ValueError):
        coerce_json_list('{"a": 1}')  # object where an array is required


async def test_create_report_attaches_warnings(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "create_report",
                {
                    "name": "Stacked",
                    "operations": [
                        {
                            "addObject": {
                                "object": {"barChart": {"dataSource": "T", "dataRoles": {"category": "C"}}},
                                "placement": {"page": {"target": "P"}},
                            }
                        }
                    ],
                },
            )
        ).data

    assert result["status"] == "created"
    assert any("renders EMPTY" in w for w in result["warnings"])


async def test_business_ruleset_accepts_stringified_signature(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    _route_folder_gets(mock_client)
    async with Client(mcp) as client:
        await client.call_tool(
            "create_business_ruleset",
            {
                "name": "RS",
                "signature": '[{"name": "score", "dataType": "decimal", "direction": "input"}]',
                "folder": "/folders/folders/f-1",
            },
        )

    body = mock_client.post.call_args[1]["json"]
    assert body["signature"][0]["name"] == "score"


async def test_report_results_carry_open_url(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"e1"'}
    async with Client(mcp) as client:
        created = (await client.call_tool("create_report", {"name": "Cars"})).data
        applied = (
            await client.call_tool(
                "apply_report_operations",
                {"report_id": "abc", "operations": [{"addPage": {"pageName": "P"}}]},
            )
        ).data

    assert created["open_url"].endswith("/SASVisualAnalytics/?reportUri=/reports/reports/test-id")
    assert applied["open_url"].endswith("/SASVisualAnalytics/?reportUri=/reports/reports/abc")


async def test_apply_text_misroute_detected_via_content_check(mcp_server_with_mock_client):
    """When a batch creates text objects and the stored content does not match,
    the result carries text_content_warning (one extra content GET)."""
    mcp, mock_client = mcp_server_with_mock_client
    etag_resp = _make_mock_response()
    etag_resp.headers = {"etag": '"e1"'}
    content_resp = _make_mock_response(
        {
            "visualElements": [
                {"@element": "Text", "name": "ve9", "labelAttribute": "Text 1",
                 "paragraphList": [{"elements": [{"text": "WRONG CONTENT"}]}]},
            ],
            "view": {"sections": [{"name": "vi7", "label": "P",
                                   "body": {"containedElementList": [{"@element": "Visual", "ref": "ve9"}]}}]},
        }
    )
    mock_client.get.side_effect = [etag_resp, content_resp]
    put_resp = _make_mock_response(
        {"operations": [{"name": "ve9", "label": "Text 1", "status": "Success"}]}, status_code=200
    )
    put_resp.content = b"x"
    mock_client.put.return_value = put_resp
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {
                    "report_id": "abc",
                    "operations": [
                        {"addObject": {"object": {"text": {"options": {"content": "Intended Title"}}},
                                       "placement": {"page": {"target": "P"}}}}
                    ],
                },
            )
        ).data

    assert result["status"] == "applied"
    assert "misroutes" in result["text_content_warning"]
    assert "Intended Title" in result["text_content_warning"]


async def test_get_castable_columns_404_is_structured(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    missing = _make_mock_response(status_code=404)
    missing.content = b""
    missing.raise_for_status = MagicMock(
        side_effect=httpx.HTTPStatusError("404", request=MagicMock(), response=missing)
    )
    mock_client.get.return_value = missing
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "get_castable_columns",
                {"server_id": "cas-shared-default", "caslib_name": "Public", "table_name": "GHOST"},
            )
        ).data

    assert result["status"] == "not_found"
    assert "PROMOTE=YES" in result["message"]
    assert "promote_table_to_memory" in result["message"]


# --- save_as is the only switch between editing in place and a new report ----
# A host layer that must send every parameter can only say "no name" with a
# blank, and a model asked to fill a required slot invents a name; the mode is
# therefore decided by the flag alone, and a contradiction is refused, never
# resolved into a surprise clone or a surprise in-place edit.


def _applied_in_place(mock_client):
    resp = _make_mock_response({"operations": [{"name": "vi1", "label": "P", "status": "Success"}]})
    resp.content = b"x"
    mock_client.get.return_value.headers = {"etag": '"e1"'}
    mock_client.put.return_value = resp


async def test_apply_report_operations_blank_save_as_fields_mean_in_place(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    _applied_in_place(mock_client)
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {
                    "report_id": "src-1",
                    "operations": [{"addPage": {"pageName": "P"}}],
                    "result_report_name": "  ",
                    "result_folder": "",
                },
            )
        ).data

    assert result["status"] == "applied"
    assert result["mode"] == "in_place"
    assert "saved_as" not in result
    body = json.loads(mock_client.put.call_args[1]["content"])
    assert "resultReportName" not in body and "resultFolder" not in body and "resultNameConflict" not in body


async def test_apply_report_operations_name_without_save_as_is_refused(mcp_server_with_mock_client):
    """The field report's shape: a layer or model supplies a name nobody asked for."""
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {
                    "report_id": "src-1",
                    "operations": [{"addPage": {"pageName": "P"}}],
                    "result_report_name": "Invented by the model",
                },
            )
        ).data

    assert result["status"] == "invalid_request"
    assert "save_as" in result["message"] and "in place" in result["message"]
    mock_client.put.assert_not_called()


async def test_apply_report_operations_folder_alone_does_not_save_as(mcp_server_with_mock_client):
    """A folder used to switch the mode on its own; now it needs the flag too."""
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {
                    "report_id": "src-1",
                    "operations": [{"addPage": {"pageName": "P"}}],
                    "result_folder": "/folders/folders/abc",
                },
            )
        ).data

    assert result["status"] == "invalid_request"
    assert "result_folder" in result["message"]
    mock_client.put.assert_not_called()


async def test_apply_report_operations_save_as_needs_a_target(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {"report_id": "src-1", "operations": [{"addPage": {"pageName": "P"}}], "save_as": True},
            )
        ).data

    assert result["status"] == "invalid_request"
    assert "neither" in result["message"]
    mock_client.put.assert_not_called()


async def test_apply_report_operations_default_is_in_place(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    _applied_in_place(mock_client)
    async with Client(mcp) as client:
        tools = {t.name: t for t in await client.list_tools()}
        result = (
            await client.call_tool(
                "apply_report_operations",
                {"report_id": "src-1", "operations": [{"addPage": {"pageName": "P"}}]},
            )
        ).data

    schema = tools["apply_report_operations"].input_schema
    assert schema["properties"]["save_as"]["default"] is False
    assert "save_as" not in schema.get("required", [])
    assert result["status"] == "applied" and result["mode"] == "in_place"


async def test_apply_report_operations_failure_parses_operation_errors(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"e1"'}
    err = _make_mock_response(status_code=400)
    err.content = b"x"
    err.text = (
        '{"operations": [{"status": "Failed", "messages": ["The target was not found in the report: veX"]}],'
        '"status": "Failed", "messages": ["Operation addObject failed at index 0"]}'
    )
    mock_client.put.return_value = err
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "apply_report_operations",
                {"report_id": "abc", "operations": [{"addPage": {"pageName": "P"}}]},
            )
        ).data

    assert result["status"] == "apply_failed"
    assert result["failed_operation_index"] == 0
    assert "veX" in result["failed_operations"][0]["messages"][0]


async def test_get_report_outline_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    content = {
        "visualElements": [{"@element": "Text", "name": "ve9", "labelAttribute": "Text 1"}],
        "view": {
            "sections": [
                {"name": "vi7", "label": "Overview",
                 "body": {"containedElementList": [{"@element": "Visual", "ref": "ve9"}]}}
            ]
        },
    }
    outline_resp = _make_mock_response(content)
    mock_client.get.return_value = outline_resp
    async with Client(mcp) as client:
        result = (await client.call_tool("get_report_outline", {"report_id": "rpt-1"})).data

    url = mock_client.get.call_args[0][0]
    assert url.endswith("/reports/reports/rpt-1/content")
    # The BIRD content read requires the vnd media type (application/json gets a 415).
    assert mock_client.get.call_args[1]["headers"]["Accept"] == "application/vnd.sas.report.content+json"
    assert result["status"] == "ok"
    assert result["pages"][0]["label"] == "Overview"
    assert result["pages"][0]["objects"][0] == {"name": "ve9", "type": "Text", "label": "Text 1"}


async def test_describe_report_objects_operation_mode(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (await client.call_tool("describe_report_objects", {"operation": "addData"})).data

    assert result["key"] == "addData"
    assert "dataItems" in result["example"]["addData"]
    mock_client.get.assert_not_called()


async def test_copy_report_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    copy_resp = _make_mock_response({"resultReportId": "copy-9"}, status_code=201)
    copy_resp.content = b'{"resultReportId": "copy-9"}'
    mock_client.put.return_value = copy_resp
    async with Client(mcp) as client:
        result = (
            await client.call_tool("copy_report", {"report_id": "src-1", "name": "My Copy"})
        ).data

    url = mock_client.put.call_args[0][0]
    assert url.endswith("/visualAnalytics/reports/src-1/copy")
    # A copy mints a new report — no ETag/If-Match handshake.
    assert "If-Match" not in mock_client.put.call_args[1]["headers"]
    body = json.loads(mock_client.put.call_args[1]["content"])
    assert body["resultReportName"] == "My Copy"
    assert body["resultNameConflict"] == "rename"
    assert result["status"] == "copied"
    assert result["id"] == "copy-9"
    assert result["source_report_id"] == "src-1"


async def test_copy_report_invalid_conflict(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (await client.call_tool("copy_report", {"report_id": "src", "on_conflict": "merge"})).data

    assert result["status"] == "invalid_request"
    mock_client.put.assert_not_called()


async def test_delete_report_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (await client.call_tool("delete_report", {"report_id": "rpt-9"})).data

    url = mock_client.delete.call_args[0][0]
    assert url.endswith("/visualAnalytics/reports/rpt-9")
    assert result["status"] == "deleted"
    assert result["report_id"] == "rpt-9"


async def test_delete_report_not_found_is_structured(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    missing = _make_mock_response(status_code=404)
    missing.content = b""
    mock_client.delete.return_value = missing
    async with Client(mcp) as client:
        result = (await client.call_tool("delete_report", {"report_id": "ghost"})).data

    assert result["status"] == "not_found"


# -----------------------------------------------------------------------
# Tier 4 — Batch Jobs & Async Execution
# -----------------------------------------------------------------------


async def test_submit_batch_job_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool(
            "submit_batch_job",
            {"sas_code": "data test; x=1; run;", "job_name": "my-test-job"},
        )

    url = mock_client.post.call_args[0][0]
    assert "/jobExecution/jobs" in url
    body = mock_client.post.call_args[1]["json"]
    assert body["name"] == "my-test-job"
    assert body["jobDefinition"]["type"] == "Compute"
    assert body["jobDefinition"]["code"] == "data test; x=1; run;"
    assert "_contextName" in body["arguments"]


async def test_submit_batch_job_default_name(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("submit_batch_job", {"sas_code": "data test; run;"})

    body = mock_client.post.call_args[1]["json"]
    assert body["name"] == "mcp-batch-job"


async def test_get_job_status_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("get_job_status", {"job_id": "job-789"})

    url = mock_client.get.call_args[0][0]
    assert "/jobExecution/jobs/job-789" in url


async def test_list_jobs_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_jobs", {"limit": 5})

    url = mock_client.get.call_args[0][0]
    assert "/jobExecution/jobs" in url
    params = mock_client.get.call_args[1]["params"]
    assert params["limit"] == 5


async def test_cancel_job_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (await client.call_tool("cancel_job", {"job_id": "job-789"})).data
    assert result == "Deleted the record for job job-789. Its compute session may still be running."

    url = mock_client.delete.call_args[0][0]
    assert "/jobExecution/jobs/job-789" in url


async def test_get_job_log_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client

    job_resp = _make_mock_response(
        {
            "state": "completed",
            "results": {
                "COMPUTE_JOB": "ABC123",
                "ABC123.log.txt": "/files/files/log-file-id",
            },
        }
    )
    log_content_resp = _make_mock_response()
    log_content_resp.text = "NOTE: The data set has 1 observation"

    original_get = mock_client.get.return_value

    def route_get(url, **kwargs):
        if "/jobExecution/jobs/job-789" in url and "/content" not in url:
            return job_resp
        if "/files/files/log-file-id/content" in url:
            return log_content_resp
        return original_get

    mock_client.get.side_effect = route_get

    async with Client(mcp) as client:
        await client.call_tool("get_job_log", {"job_id": "job-789"})

    mock_client.get.side_effect = None
    mock_client.get.return_value = original_get

    calls = mock_client.get.call_args_list
    job_call = next(c for c in calls if "/jobExecution/jobs/job-789" in c[0][0] and "/content" not in c[0][0])
    assert "/jobExecution/jobs/job-789" in job_call[0][0]

    log_call = next(c for c in calls if "/files/files/log-file-id/content" in c[0][0])
    assert "/files/files/log-file-id/content" in log_call[0][0]


# -----------------------------------------------------------------------
# Tier 5 — Model Management & Scoring
# -----------------------------------------------------------------------


async def test_list_ml_projects_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_ml_projects", {"limit": 10})

    url = mock_client.get.call_args[0][0]
    assert "/mlPipelineAutomation/projects" in url
    params = mock_client.get.call_args[1]["params"]
    assert params["limit"] == 10


async def test_create_ml_project_binary_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"state": "loaded", "scope": "global"})
    async with Client(mcp) as client:
        await client.call_tool(
            "create_ml_project",
            {
                "project_name": "Fraud Detection",
                "caslib_name": "Public",
                "table_name": "HMEQ",
                "target_variable": "BAD",
                "description": "Binary classification project",
                "prediction_type": "binary",
                "target_event_level": "1",
            },
        )

    url = mock_client.post.call_args[0][0]
    assert "/mlPipelineAutomation/projects" in url
    body = mock_client.post.call_args[1]["json"]

    assert body["name"] == "Fraud Detection"
    assert body["description"] == "Binary classification project"
    assert body["type"] == "predictive"
    assert body["dataTableUri"].endswith("/tables/HMEQ")
    assert body["pipelineBuildMethod"] == "automatic"

    settings = body["settings"]
    assert settings["applyGlobalMetadata"] is True
    assert settings["autoRun"] is True
    assert settings["numberOfModels"] == 5

    attrs = body["analyticsProjectAttributes"]
    assert attrs["targetVariable"] == "BAD"
    assert attrs["targetLevel"] == "binary"
    assert attrs["partitionEnabled"] is True
    assert attrs["classSelectionStatistic"] == "ks"
    assert attrs["targetEventLevel"] == "1"

    assert "predictionType" not in body
    assert "predictionType" not in attrs
    assert "targetVariable" not in body


async def test_create_ml_project_interval_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"state": "loaded", "scope": "global"})
    async with Client(mcp) as client:
        await client.call_tool(
            "create_ml_project",
            {
                "project_name": "Price Prediction",
                "caslib_name": "Public",
                "table_name": "CARS",
                "target_variable": "MSRP",
                "prediction_type": "interval",
            },
        )

    body = mock_client.post.call_args[1]["json"]
    attrs = body["analyticsProjectAttributes"]
    assert attrs["targetLevel"] == "interval"
    assert attrs["classSelectionStatistic"] == "ase"
    assert "targetEventLevel" not in attrs


async def test_create_ml_project_nominal_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"state": "loaded", "scope": "global"})
    async with Client(mcp) as client:
        await client.call_tool(
            "create_ml_project",
            {
                "project_name": "Multi Class",
                "caslib_name": "Public",
                "table_name": "IRIS",
                "target_variable": "Species",
                "prediction_type": "nominal",
                "target_event_level": "setosa",
            },
        )

    body = mock_client.post.call_args[1]["json"]
    attrs = body["analyticsProjectAttributes"]
    assert attrs["targetLevel"] == "nominal"
    assert attrs["classSelectionStatistic"] == "ks"
    assert attrs["targetEventLevel"] == "setosa"


async def test_create_ml_project_auto_run_false(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"state": "loaded", "scope": "global"})
    async with Client(mcp) as client:
        await client.call_tool(
            "create_ml_project",
            {
                "project_name": "No Auto Run",
                "caslib_name": "Public",
                "table_name": "T",
                "target_variable": "Y",
                "auto_run": False,
            },
        )

    body = mock_client.post.call_args[1]["json"]
    assert body["settings"]["autoRun"] is False


async def test_create_ml_project_default_server_in_uri(mcp_server_with_mock_client):
    """server_id defaults to cas-shared-default and is woven into the data-table URI."""
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"state": "loaded", "scope": "global"})
    async with Client(mcp) as client:
        await client.call_tool(
            "create_ml_project",
            {
                "project_name": "Defaults",
                "caslib_name": "Public",
                "table_name": "HMEQ",
                "target_variable": "BAD",
            },
        )
    body = mock_client.post.call_args[1]["json"]
    assert body["dataTableUri"] == ("/dataTables/dataSources/cas~fs~cas-shared-default~fs~Public/tables/HMEQ")


async def test_create_ml_project_rejects_non_global_table(mcp_server_with_mock_client):
    """Pre-flight: an unloaded/session-scoped table is rejected without a POST."""
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"state": "unloaded", "scope": None})
    async with Client(mcp) as client:
        result = await client.call_tool(
            "create_ml_project",
            {
                "project_name": "Bad",
                "caslib_name": "Public",
                "table_name": "NOT_LOADED",
                "target_variable": "Y",
            },
        )
    assert result.data["status"] == "table_not_global"
    mock_client.post.assert_not_called()


async def test_create_ml_project_table_not_found(mcp_server_with_mock_client):
    """Pre-flight: a missing table returns a not_found status, no POST."""
    mcp, mock_client = mcp_server_with_mock_client
    resp = _make_mock_response(status_code=404)
    resp.raise_for_status = MagicMock(
        side_effect=httpx.HTTPStatusError("missing", request=MagicMock(), response=MagicMock(status_code=404))
    )
    mock_client.get.return_value = resp
    async with Client(mcp) as client:
        result = await client.call_tool(
            "create_ml_project",
            {
                "project_name": "Bad",
                "caslib_name": "Public",
                "table_name": "GHOST",
                "target_variable": "Y",
            },
        )
    assert result.data["status"] == "table_not_found"
    mock_client.post.assert_not_called()


async def test_list_publishing_destinations_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool(
            "list_publishing_destinations",
            {"limit": 25, "start": 10, "filter_name": "mas"},
        )

    url = mock_client.get.call_args[0][0]
    assert "/modelPublish/destinations" in url
    params = mock_client.get.call_args[1]["params"]
    assert params["limit"] == 25
    assert params["start"] == 10
    assert params["filter"] == "contains(name,'mas')"


async def test_publish_ml_champion_model_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    with patch(
        "sas_mcp_server.helpers.auto_ml_helpers.ml_register_publish",
        new_callable=AsyncMock,
    ) as mock_publish:
        mock_publish.return_value = {"message": "published"}
        async with Client(mcp) as client:
            await client.call_tool(
                "publish_ml_champion_model",
                {"project_id": "proj-123", "destination_name": "MAS"},
            )

    mock_publish.assert_awaited_once()
    args = mock_publish.await_args.args
    assert isinstance(args[0], auto_ml_helpers.MLPublishProps)
    assert args[0].project_id == "proj-123"
    assert args[0].destination_name == "MAS"
    assert args[1] is mock_client


async def test_register_ml_champion_model_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    with patch(
        "sas_mcp_server.helpers.auto_ml_helpers.ml_register_publish",
        new_callable=AsyncMock,
    ) as mock_register:
        mock_register.return_value = {"message": "registered"}
        async with Client(mcp) as client:
            await client.call_tool(
                "register_ml_champion_model",
                {"project_id": "proj-123"},
            )

    mock_register.assert_awaited_once()
    args = mock_register.await_args.args
    assert isinstance(args[0], auto_ml_helpers.MLRegisterProps)
    assert args[0].project_id == "proj-123"
    assert args[1] is mock_client


async def test_run_ml_project_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {
        "etag": '"test-etag"',
        "Content-Type": "application/json",
    }
    mock_client.get.return_value.json = MagicMock(return_value={"id": "proj-123", "name": "Test"})
    async with Client(mcp) as client:
        await client.call_tool("run_ml_project", {"project_id": "proj-123"})

    get_url = mock_client.get.call_args[0][0]
    assert "/mlPipelineAutomation/projects/proj-123" in get_url

    put_url = mock_client.put.call_args[0][0]
    assert "/mlPipelineAutomation/projects/proj-123" in put_url
    params = mock_client.put.call_args[1]["params"]
    assert params == {"action": "retrainProject"}
    headers = mock_client.put.call_args[1]["headers"]
    assert headers["If-Match"] == '"test-etag"'
    assert headers["Accept-Language"] == "en"
    assert "content" in mock_client.put.call_args[1]


async def test_list_registered_models_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_registered_models", {})

    url = mock_client.get.call_args[0][0]
    assert "/modelRepository/models" in url


async def test_list_mas_modules_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_mas_modules", {})

    url = mock_client.get.call_args[0][0]
    assert "/microanalyticScore/modules" in url


async def test_score_data_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool(
            "score_data",
            {
                "module_id": "mod-1",
                "step_id": "score",
                "input_data": {"age": 35, "income": 50000},
            },
        )

    url = mock_client.post.call_args[0][0]
    assert "/microanalyticScore/modules/mod-1/steps/score" in url
    body = mock_client.post.call_args[1]["json"]
    assert "inputs" in body
    input_names = {inp["name"] for inp in body["inputs"]}
    assert input_names == {"age", "income"}
    input_values = {inp["name"]: inp["value"] for inp in body["inputs"]}
    assert input_values["age"] == 35
    assert input_values["income"] == 50000


# -----------------------------------------------------------------------
# Business Rules & Decisions
# -----------------------------------------------------------------------

_FOLDER = {"id": "f-1", "name": "Decisions"}
_FOLDER_ANCESTORS = [{"name": "Content"}, {"name": "Public"}]  # nearest first
_FOLDER_INFO = {
    "id": "f-1",
    "uri": "/folders/folders/f-1",
    "name": "Decisions",
    "path": "/Public/Content/Decisions",
}


def _route_folder_gets(mock_client, asset_ancestors=None):
    """Answer the folder lookups; every other GET gets the fixture's default.

    *asset_ancestors* is what ``/folders/ancestors`` returns for an asset
    (rule set or decision): a list for an asset in a folder, None for 404.
    """
    default = mock_client.get.return_value

    def get(url, *args, **kwargs):
        child = (kwargs.get("params") or {}).get("childUri", "")
        if url.endswith("/folders/ancestors"):
            if child == "/folders/folders/f-1":
                return _make_mock_response(_FOLDER_ANCESTORS)
            if asset_ancestors is None:
                return _make_mock_response({"message": "not in a folder"}, status_code=404)
            return _make_mock_response(asset_ancestors)
        if url.endswith("/folders/folders/f-1"):
            return _make_mock_response(_FOLDER)
        return default

    mock_client.get.side_effect = get


async def test_create_business_ruleset_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    _route_folder_gets(mock_client)
    async with Client(mcp) as client:
        await client.call_tool(
            "create_business_ruleset",
            {
                "name": "CreditRisk_ScoringRules",
                "signature": [
                    {"name": "credit_score", "dataType": "integer", "direction": "input"},
                    {"name": "risk_category", "dataType": "string", "direction": "output"},
                ],
                "description": "Derives risk category from credit score",
                "folder": "/folders/folders/f-1",
            },
        )

    url = mock_client.post.call_args[0][0]
    assert "/businessRules/ruleSets" in url
    assert mock_client.post.call_args[1]["params"] == {"parentFolderUri": "/folders/folders/f-1"}
    body = mock_client.post.call_args[1]["json"]
    assert body["name"] == "CreditRisk_ScoringRules"
    assert body["description"] == "Derives risk category from credit score"
    assert len(body["signature"]) == 2
    assert body["signature"][0]["name"] == "credit_score"


async def test_update_business_ruleset_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"rs-etag"', "Content-Type": "application/json"}
    async with Client(mcp) as client:
        await client.call_tool(
            "update_business_ruleset",
            {
                "ruleset_id": "rs-1",
                "name": "CreditRisk_ScoringRules",
                "signature": [{"name": "credit_score", "dataType": "integer", "direction": "input"}],
            },
        )

    get_url = mock_client.get.call_args_list[0][0][0]
    assert "/businessRules/ruleSets/rs-1" in get_url
    put_url = mock_client.put.call_args[0][0]
    assert "/businessRules/ruleSets/rs-1" in put_url
    headers = mock_client.put.call_args[1]["headers"]
    assert headers["If-Match"] == '"rs-etag"'
    sent_body = json.loads(mock_client.put.call_args[1]["content"])
    assert sent_body["name"] == "CreditRisk_ScoringRules"
    assert sent_body["signature"][0]["name"] == "credit_score"


async def test_get_business_ruleset_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("get_business_ruleset", {"ruleset_id": "rs-1"})

    url = mock_client.get.call_args[0][0]
    assert "/businessRules/ruleSets/rs-1" in url


async def test_list_business_rulesets_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_business_rulesets", {"filter_name": "CreditRisk"})

    url = mock_client.get.call_args[0][0]
    assert "/businessRules/ruleSets" in url
    params = mock_client.get.call_args[1]["params"]
    assert params["filter"] == "contains(name,'CreditRisk')"


async def test_delete_business_ruleset_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = await client.call_tool("delete_business_ruleset", {"ruleset_id": "rs-1"})

    delete_url = mock_client.delete.call_args[0][0]
    assert "/businessRules/ruleSets/rs-1" in delete_url
    assert "rs-1" in result.data


async def test_lock_business_ruleset_revision_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.json = MagicMock(
        return_value={
            "name": "CreditRisk_ScoringRules",
            "description": "desc",
            "signature": [{"name": "credit_score", "dataType": "integer", "direction": "input"}],
            "rules": [{"id": "rule-1", "name": "Risk_High"}],
        }
    )
    async with Client(mcp) as client:
        await client.call_tool("lock_business_ruleset_revision", {"ruleset_id": "rs-1"})

    # first GET reads the rule set with its rules; a revision listing follows the POST
    get_headers = mock_client.get.call_args_list[0][1]["headers"]
    assert get_headers["Accept"] == "application/vnd.sas.business.rule.set.integral+json"
    post_url = mock_client.post.call_args[0][0]
    assert "/businessRules/ruleSets/rs-1/revisions" in post_url
    params = mock_client.post.call_args[1]["params"]
    assert params["revisionType"] == "minor"
    sent_body = json.loads(mock_client.post.call_args[1]["content"])
    assert sent_body["rules"] == [{"id": "rule-1", "name": "Risk_High"}]


async def test_list_business_ruleset_revisions_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_business_ruleset_revisions", {"ruleset_id": "rs-1"})

    url = mock_client.get.call_args[0][0]
    assert "/businessRules/ruleSets/rs-1/revisions" in url


async def test_create_business_rule_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool(
            "create_business_rule",
            {
                "ruleset_id": "rs-1",
                "name": "Risk_High",
                "conditional": "if",
                "rule_fired_tracking_enabled": True,
                "conditions": [
                    {
                        "type": "complex",
                        "expression": "credit_score < 650",
                        "term": {"name": "credit_score", "dataType": "integer", "direction": "input"},
                    }
                ],
                "actions": [
                    {
                        "type": "assignment",
                        "term": {"name": "risk_category", "dataType": "string", "direction": "output"},
                        "expression": '"High"',
                    }
                ],
            },
        )

    url = mock_client.post.call_args[0][0]
    assert "/businessRules/ruleSets/rs-1/rules" in url
    params = mock_client.post.call_args[1]["params"]
    assert params["createVariables"] == 1
    body = mock_client.post.call_args[1]["json"]
    assert body["name"] == "Risk_High"
    assert body["conditional"] == "if"
    assert body["ruleFiredTrackingEnabled"] is True
    assert body["conditions"][0]["expression"] == "credit_score < 650"


async def test_update_business_rule_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"rule-etag"', "Content-Type": "application/json"}
    async with Client(mcp) as client:
        await client.call_tool(
            "update_business_rule",
            {
                "ruleset_id": "rs-1",
                "rule_id": "rule-1",
                "name": "Risk_High",
                "conditional": "if",
                "rule_fired_tracking_enabled": True,
                "conditions": [{"type": "complex", "expression": "credit_score < 600",
                                 "term": {"name": "credit_score", "dataType": "integer", "direction": "input"}}],
                "actions": [{"type": "assignment",
                             "term": {"name": "risk_category", "dataType": "string", "direction": "output"},
                             "expression": '"High"'}],
            },
        )

    get_url = mock_client.get.call_args[0][0]
    assert "/businessRules/ruleSets/rs-1/rules/rule-1" in get_url
    put_url = mock_client.put.call_args[0][0]
    assert "/businessRules/ruleSets/rs-1/rules/rule-1" in put_url
    headers = mock_client.put.call_args[1]["headers"]
    assert headers["If-Match"] == '"rule-etag"'
    sent_body = json.loads(mock_client.put.call_args[1]["content"])
    assert sent_body["name"] == "Risk_High"
    assert sent_body["conditional"] == "if"
    assert sent_body["ruleFiredTrackingEnabled"] is True
    assert sent_body["conditions"][0]["expression"] == "credit_score < 600"


async def test_get_business_rule_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("get_business_rule", {"ruleset_id": "rs-1", "rule_id": "rule-1"})

    url = mock_client.get.call_args[0][0]
    assert "/businessRules/ruleSets/rs-1/rules/rule-1" in url


async def test_list_business_rules_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_business_rules", {"ruleset_id": "rs-1"})

    url = mock_client.get.call_args[0][0]
    assert "/businessRules/ruleSets/rs-1/rules" in url


async def test_delete_business_rule_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = await client.call_tool(
            "delete_business_rule", {"ruleset_id": "rs-1", "rule_id": "rule-1"}
        )

    delete_url = mock_client.delete.call_args[0][0]
    assert "/businessRules/ruleSets/rs-1/rules/rule-1" in delete_url
    assert "rule-1" in result.data
    assert "rs-1" in result.data


async def test_create_decision_flow_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    _route_folder_gets(mock_client)
    async with Client(mcp) as client:
        await client.call_tool(
            "create_decision_flow",
            {
                "name": "CreditRisk_Decision",
                "folder": "/folders/folders/f-1",
                "signature": [
                    {"name": "credit_score", "direction": "input", "dataType": "integer"},
                    {"name": "risk_category", "direction": "output", "dataType": "string"},
                ],
                "rule_set_steps": [
                    {
                        "ruleSetId": "rs-1",
                        "versionId": "ver-1",
                        "mappings": [
                            {"stepTermName": "credit_score", "direction": "input",
                             "targetDecisionTermName": "credit_score"},
                            {"stepTermName": "risk_category", "direction": "output",
                             "targetDecisionTermName": "risk_category"},
                        ],
                    }
                ],
            },
        )

    url = mock_client.post.call_args[0][0]
    assert "/decisions/flows" in url
    assert mock_client.post.call_args[1]["params"] == {"parentFolderUri": "/folders/folders/f-1"}
    body = mock_client.post.call_args[1]["json"]
    assert body["name"] == "CreditRisk_Decision"
    steps = body["flow"]["steps"]
    assert len(steps) == 1
    assert steps[0]["type"] == "application/vnd.sas.decision.step.ruleset"
    assert steps[0]["ruleset"] == {"id": "rs-1", "versionId": "ver-1"}
    assert steps[0]["mappings"][0]["stepTermName"] == "credit_score"


async def test_update_decision_flow_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"dec-etag"', "Content-Type": "application/json"}
    async with Client(mcp) as client:
        await client.call_tool(
            "update_decision_flow",
            {
                "decision_id": "dec-1",
                "name": "CreditRisk_Decision",
                "signature": [{"name": "credit_score", "direction": "input", "dataType": "integer"}],
                "rule_set_steps": [
                    {
                        "ruleSetId": "rs-1",
                        "versionId": "ver-2",
                        "mappings": [{"stepTermName": "credit_score", "direction": "input",
                                       "targetDecisionTermName": "credit_score"}],
                    }
                ],
            },
        )

    get_url = mock_client.get.call_args_list[0][0][0]
    assert "/decisions/flows/dec-1" in get_url
    put_url = mock_client.put.call_args[0][0]
    assert "/decisions/flows/dec-1" in put_url
    headers = mock_client.put.call_args[1]["headers"]
    assert headers["If-Match"] == '"dec-etag"'
    sent_body = json.loads(mock_client.put.call_args[1]["content"])
    step = sent_body["flow"]["steps"][0]
    assert step["type"] == "application/vnd.sas.decision.step.ruleset"
    assert step["ruleset"] == {"id": "rs-1", "versionId": "ver-2"}
    assert step["mappings"][0]["stepTermName"] == "credit_score"


async def test_get_decision_flow_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("get_decision_flow", {"decision_id": "dec-1"})

    url = mock_client.get.call_args[0][0]
    assert "/decisions/flows/dec-1" in url


async def test_list_decision_flows_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_decision_flows", {"filter_name": "CreditRisk_Decision"})

    url = mock_client.get.call_args[0][0]
    assert "/decisions/flows" in url
    params = mock_client.get.call_args[1]["params"]
    assert params["filter"] == "contains(name,'CreditRisk_Decision')"


async def test_delete_decision_flow_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = await client.call_tool("delete_decision_flow", {"decision_id": "dec-1"})

    delete_url = mock_client.delete.call_args[0][0]
    assert "/decisions/flows/dec-1" in delete_url
    assert "dec-1" in result.data


async def test_get_decision_flow_code_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.text = "package Decision_dec_1 / inline;"
    async with Client(mcp) as client:
        result = await client.call_tool("get_decision_flow_code", {"decision_id": "dec-1"})

    url = mock_client.get.call_args[0][0]
    assert "/decisions/flows/dec-1/code" in url
    headers = mock_client.get.call_args[1]["headers"]
    assert headers["Accept"] == "text/vnd.sas.source.ds2"
    assert result.data == "package Decision_dec_1 / inline;"


async def test_lock_decision_flow_revision_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.json = MagicMock(
        return_value={
            "name": "CreditRisk_Decision",
            "description": "desc",
            "signature": [{"name": "credit_score", "direction": "input", "dataType": "integer"}],
            "flow": {"steps": [{"type": "application/vnd.sas.decision.step.ruleset"}]},
        }
    )
    async with Client(mcp) as client:
        await client.call_tool("lock_decision_flow_revision", {"decision_id": "dec-1"})

    post_url = mock_client.post.call_args[0][0]
    assert "/decisions/flows/dec-1/revisions" in post_url
    sent_body = json.loads(mock_client.post.call_args[1]["content"])
    assert sent_body["flow"]["steps"] == [{"type": "application/vnd.sas.decision.step.ruleset"}]


async def test_list_decision_flow_revisions_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_decision_flow_revisions", {"decision_id": "dec-1"})

    url = mock_client.get.call_args[0][0]
    assert "/decisions/flows/dec-1/revisions" in url


async def test_get_decision_flow_revision_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool(
            "get_decision_flow_revision", {"decision_id": "dec-1", "revision_id": "rev-1"}
        )

    url = mock_client.get.call_args[0][0]
    assert "/decisions/flows/dec-1/revisions/rev-1" in url


async def test_publish_decision_flow_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.text = "package Decision_dec_1 / inline;"
    mock_client.get.return_value.json = MagicMock(
        return_value={"state": "completed", "moduleId": "decision_rev_1", "errors": []}
    )
    mock_client.post.return_value.json = MagicMock(
        return_value={
            "items": [{
                "id": "pub-1",
                "state": "pending",
                "properties": {"masModules": [{"jobUri": "/microanalyticScore/jobs/job-1"}]},
            }]
        }
    )
    async with Client(mcp) as client:
        result = (await client.call_tool(
            "publish_decision_flow",
            {"decision_id": "dec-1", "revision_id": "rev-1", "publish_name": "CreditRisk_Decision_v1"},
        )).data

    get_urls = [c.args[0] for c in mock_client.get.call_args_list]
    assert any("/decisions/flows/dec-1/revisions/rev-1/code" in u for u in get_urls)
    assert any("/microanalyticScore/jobs/job-1" in u for u in get_urls)
    code_call = next(c for c in mock_client.get.call_args_list if c.args[0].endswith("/code"))
    # CAS code (the default target) reads lookup tables as CAS formats, which MAS refuses.
    assert code_call.kwargs["params"] == {"codeTarget": "microAnalyticService"}

    post_url = mock_client.post.call_args[0][0]
    assert "/modelPublish/models" in post_url
    post_headers = mock_client.post.call_args[1]["headers"]
    assert post_headers["Content-Type"] == "application/vnd.sas.models.publishing.request+json"
    sent_body = json.loads(mock_client.post.call_args[1]["content"])
    assert sent_body["name"] == "CreditRisk_Decision_v1"
    assert sent_body["destinationName"] == "maslocal"
    # The module is named after the publish name, as SAS Intelligent Decisioning does.
    assert sent_body["modelContents"][0]["code"] == "package CreditRisk_Decision_v1 / inline;"
    assert sent_body["modelContents"][0]["sourceUri"] == "/decisions/flows/dec-1/revisions/rev-1"
    assert result["id"] == "pub-1"
    assert result["moduleId"] == "decision_rev_1"
    assert result["moduleState"] == "completed"


async def test_publish_decision_flow_polls_model_then_job(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    # POST returns a publish record with no masModules yet, forcing phase 1 to
    # re-fetch the model before the job URI is available.
    mock_client.post.return_value.json = MagicMock(
        return_value={"items": [{"id": "pub-1", "state": "pending", "properties": {}}]}
    )
    code_resp = _make_mock_response(text="package X;")
    model_resp = _make_mock_response(
        {"id": "pub-1", "properties": {"masModules": [{"jobUri": "/microanalyticScore/jobs/job-1"}]}}
    )
    job_resp = _make_mock_response({"state": "completed", "moduleId": "decision_rev_1"})
    mock_client.get.side_effect = [code_resp, model_resp, job_resp]

    with patch("sas_mcp_server.tools.decisioning.asyncio.sleep", new=AsyncMock()):
        async with Client(mcp) as client:
            result = (await client.call_tool(
                "publish_decision_flow",
                {"decision_id": "dec-1", "revision_id": "rev-1", "publish_name": "P", "poll_timeout": 5},
            )).data

    get_urls = [c.args[0] for c in mock_client.get.call_args_list]
    assert any("/modelPublish/models/pub-1" in u for u in get_urls)
    assert any("/microanalyticScore/jobs/job-1" in u for u in get_urls)
    assert result["moduleId"] == "decision_rev_1"
    assert result["moduleState"] == "completed"


async def test_publish_decision_flow_pending_when_post_returns_no_id(mcp_server_with_mock_client):
    """A publish POST response with no 'id' must not trigger GET /modelPublish/models/None.

    Instead the tool stops polling and returns a graceful pending record.
    """
    mcp, mock_client = mcp_server_with_mock_client
    # POST record carries no 'id' and no masModules jobUri yet.
    mock_client.post.return_value.json = MagicMock(
        return_value={"items": [{"state": "pending", "properties": {}}]}
    )
    code_resp = _make_mock_response(text="package X;")
    mock_client.get.side_effect = [code_resp]

    with patch("sas_mcp_server.tools.decisioning.asyncio.sleep", new=AsyncMock()) as mock_sleep:
        async with Client(mcp) as client:
            result = (await client.call_tool(
                "publish_decision_flow",
                {"decision_id": "dec-1", "revision_id": "rev-1", "publish_name": "P", "poll_timeout": 5},
            )).data

    # Only the DS2 code fetch happened — never re-fetched the model by a None id.
    assert len(mock_client.get.call_args_list) == 1
    assert "/decisions/flows/dec-1/revisions/rev-1/code" in mock_client.get.call_args_list[0].args[0]
    assert result["moduleState"] == "pending"
    mock_sleep.assert_not_awaited()


async def test_create_decision_flow_rejects_step_missing_key(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    raised = False
    async with Client(mcp) as client:
        try:
            await client.call_tool("create_decision_flow", {
                "name": "D",
                "signature": [{"name": "x", "direction": "input", "dataType": "integer"}],
                "rule_set_steps": [{"ruleSetId": "rs-1", "mappings": []}],
            })
        except Exception as e:  # noqa: BLE001
            raised = True
            assert "versionId" in str(e)
    assert raised, "expected a validation error naming the missing versionId key"
    mock_client.post.assert_not_called()


_RULESET_ARGS = {
    "name": "RS",
    "signature": [{"name": "score", "dataType": "decimal", "direction": "input"}],
}
_FLOW_ARGS = {
    "name": "D",
    "signature": [{"name": "score", "direction": "input", "dataType": "decimal"}],
    "rule_set_steps": [{"ruleSetId": "rs-1", "versionId": "v-1", "mappings": []}],
}


@pytest.mark.parametrize(
    ("tool", "args", "what"),
    [
        ("create_business_ruleset", _RULESET_ARGS, "rule set"),
        ("create_decision_flow", _FLOW_ARGS, "decision"),
    ],
)
async def test_create_without_any_folder_is_refused(mcp_server_with_mock_client, monkeypatch, tool, args, what):
    """No folder argument and no MCP_DEFAULT_FOLDER: refuse, and say to ask the user."""
    monkeypatch.setattr("sas_mcp_server.config.MCP_DEFAULT_FOLDER", "")
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = await client.call_tool(tool, args, raise_on_error=False)
    assert result.is_error
    message = result.content[0].text
    assert f"No folder was given for the {what}" in message
    assert "Ask the user where to store it" in message
    mock_client.post.assert_not_called()


@pytest.mark.parametrize(
    ("tool", "args", "endpoint"),
    [
        ("create_business_ruleset", _RULESET_ARGS, "/businessRules/ruleSets"),
        ("create_decision_flow", _FLOW_ARGS, "/decisions/flows"),
    ],
)
async def test_create_uses_default_folder(mcp_server_with_mock_client, monkeypatch, tool, args, endpoint):
    monkeypatch.setattr("sas_mcp_server.config.MCP_DEFAULT_FOLDER", "/folders/folders/f-1")
    mcp, mock_client = mcp_server_with_mock_client
    _route_folder_gets(mock_client)
    async with Client(mcp) as client:
        result = (await client.call_tool(tool, args)).data
    assert mock_client.post.call_args[0][0].endswith(endpoint)
    assert mock_client.post.call_args[1]["params"] == {"parentFolderUri": "/folders/folders/f-1"}
    assert result["folder"] == _FOLDER_INFO


async def test_create_folder_argument_beats_default(mcp_server_with_mock_client, monkeypatch):
    monkeypatch.setattr("sas_mcp_server.config.MCP_DEFAULT_FOLDER", "/folders/folders/@myFolder")
    mcp, mock_client = mcp_server_with_mock_client
    _route_folder_gets(mock_client)
    async with Client(mcp) as client:
        await client.call_tool("create_business_ruleset", {**_RULESET_ARGS, "folder": "/folders/folders/f-1"})
    assert mock_client.post.call_args[1]["params"] == {"parentFolderUri": "/folders/folders/f-1"}
    fetched = [c[0][0] for c in mock_client.get.call_args_list]
    assert not any("@myFolder" in url for url in fetched)


async def test_create_resolves_a_folder_path(mcp_server_with_mock_client):
    """A path is looked up with POST /folders/paths; its id becomes parentFolderUri."""
    mcp, mock_client = mcp_server_with_mock_client
    path_resp = _make_mock_response({"id": "f-9", "name": "MCP Created"})
    created = _make_mock_response({"id": "rs-1"}, status_code=201)
    mock_client.post.side_effect = [path_resp, created]
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "create_business_ruleset", {**_RULESET_ARGS, "folder": "/Public/Content/MCP Created"}
            )
        ).data
    lookup, create = mock_client.post.call_args_list
    assert lookup[0][0].endswith("/folders/paths")
    assert lookup[1]["json"] == {"items": ["Public", "Content", "MCP Created"], "contentType": "folder"}
    assert create[1]["params"] == {"parentFolderUri": "/folders/folders/f-9"}
    assert result["folder"] == {
        "id": "f-9",
        "uri": "/folders/folders/f-9",
        "name": "MCP Created",
        "path": "/Public/Content/MCP Created",
    }


async def test_create_with_unknown_path_creates_nothing(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    missing = _make_mock_response(
        {"message": 'The item "Nope" could not be found in the path "Public".'}, status_code=404
    )
    mock_client.post.side_effect = [missing]
    async with Client(mcp) as client:
        result = await client.call_tool(
            "create_decision_flow", {**_FLOW_ARGS, "folder": "/Public/Nope"}, raise_on_error=False
        )
    assert result.is_error
    assert "There is no folder '/Public/Nope'" in result.content[0].text
    assert "could not be found" in result.content[0].text
    assert mock_client.post.call_count == 1  # the lookup only, no create


async def test_update_files_a_folderless_ruleset(mcp_server_with_mock_client):
    """An update to a rule set in no folder files it into the folder given."""
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"e"', "Content-Type": "application/json"}
    _route_folder_gets(mock_client, asset_ancestors=None)
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "update_business_ruleset",
                {"ruleset_id": "rs-1", **_RULESET_ARGS, "folder": "/folders/folders/f-1"},
            )
        ).data
    member = mock_client.post.call_args
    assert member[0][0].endswith("/folders/folders/f-1/members")
    assert member[1]["json"] == {
        "uri": "/businessRules/ruleSets/rs-1",
        "type": "child",
        "name": "RS",
        "contentType": "ruleSet",
    }
    assert result["folder"] == {**_FOLDER_INFO, "status": "filed"}


async def test_update_keeps_existing_folder(mcp_server_with_mock_client):
    """A decision already in a folder stays there, even when another folder is named."""
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"e"', "Content-Type": "application/json"}
    in_folder = [{"id": "f-7", "name": "MCP Created"}, {"name": "Content"}, {"name": "Public"}]
    _route_folder_gets(mock_client, asset_ancestors=in_folder)
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "update_decision_flow",
                {"decision_id": "dec-1", **_FLOW_ARGS, "folder": "/folders/folders/f-1"},
            )
        ).data
    mock_client.post.assert_not_called()
    folder = result["folder"]
    assert folder["status"] == "unchanged"
    assert folder["path"] == "/Public/Content/MCP Created"
    assert folder["uri"] == "/folders/folders/f-7"
    assert "keeps it" in folder["note"]


async def test_update_of_folderless_asset_without_folder_still_succeeds(mcp_server_with_mock_client, monkeypatch):
    monkeypatch.setattr("sas_mcp_server.config.MCP_DEFAULT_FOLDER", "")
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value.headers = {"etag": '"e"', "Content-Type": "application/json"}
    _route_folder_gets(mock_client, asset_ancestors=None)
    async with Client(mcp) as client:
        result = (await client.call_tool("update_business_ruleset", {"ruleset_id": "rs-1", **_RULESET_ARGS})).data
    mock_client.put.assert_called_once()
    mock_client.post.assert_not_called()
    assert result["folder"]["status"] == "none"
    assert "Ask the user where to store it" in result["folder"]["note"]


async def test_find_folder_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    _route_folder_gets(mock_client)
    async with Client(mcp) as client:
        result = (await client.call_tool("find_folder", {"folder": "/folders/folders/f-1"})).data
    assert result == _FOLDER_INFO


async def test_get_mas_module_step_signature_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool(
            "get_mas_module_step_signature", {"module_id": "mod-1", "step_id": "execute"}
        )

    url = mock_client.get.call_args[0][0]
    assert "/microanalyticScore/modules/mod-1/steps/execute" in url


# -----------------------------------------------------------------------
# execute_sas_code (uses run_one_snippet, not _make_client)
# -----------------------------------------------------------------------


async def test_execute_sas_code_request(mcp_server_with_mock_client):
    mcp, _ = mcp_server_with_mock_client
    with patch("sas_mcp_server.tools.compute.run_one_snippet") as mock_run:
        mock_run.return_value = {
            "snippet_id": "1",
            "state": "completed",
            "log": "LOG",
            "listing": "LISTING",
        }
        async with Client(mcp) as client:
            result = await client.call_tool("execute_sas_code", {"sas_code": "data test; x=1; run;"})

        mock_run.assert_called_once_with("data test; x=1; run;", "1", "test-token", html_results=True, workspace=None)
        assert result.data == {
            "snippet_id": "1",
            "state": "completed",
            "log": "LOG",
            "listing": "LISTING",
        }


async def test_execute_sas_code_fresh_session_resets_first(mcp_server_with_mock_client):
    """fresh_session=True discards the cached compute session before running."""
    mcp, _ = mcp_server_with_mock_client
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value="CLIENT")
    cm.__aexit__ = AsyncMock(return_value=False)
    with patch("sas_mcp_server.tools.compute.run_one_snippet") as mock_run, \
         patch("sas_mcp_server.tools.compute.reset_cached_session", new_callable=AsyncMock) as mock_reset, \
         patch("sas_mcp_server.tools.compute.make_client", return_value=cm):
        mock_run.return_value = {"snippet_id": "1", "state": "completed", "log": "", "listing": ""}
        async with Client(mcp) as client:
            await client.call_tool(
                "execute_sas_code", {"sas_code": "data _null_; run;", "fresh_session": True}
            )
        mock_reset.assert_awaited_once()
        assert mock_reset.await_args[0][0] == "CLIENT"
        mock_run.assert_called_once_with("data _null_; run;", "1", "test-token", html_results=True, workspace=None)


async def test_execute_sas_code_html_results_can_be_turned_off(mcp_server_with_mock_client):
    """html_results is on by default; off submits the code exactly as given."""
    mcp, _ = mcp_server_with_mock_client
    with patch("sas_mcp_server.tools.compute.run_one_snippet") as mock_run:
        mock_run.return_value = {"snippet_id": "1", "state": "completed", "log": "", "listing": ""}
        async with Client(mcp) as client:
            tools = {t.name: t for t in await client.list_tools()}
            await client.call_tool("execute_sas_code", {"sas_code": "data _null_; run;", "html_results": False})
        assert tools["execute_sas_code"].input_schema["properties"]["html_results"]["default"] is True
        assert "html_results" not in tools["execute_sas_code"].input_schema.get("required", [])
        mock_run.assert_called_once_with("data _null_; run;", "1", "test-token", html_results=False, workspace=None)


async def test_execute_sas_code_default_keeps_session(mcp_server_with_mock_client):
    """Without fresh_session, the cached session is reused untouched."""
    mcp, _ = mcp_server_with_mock_client
    with patch("sas_mcp_server.tools.compute.run_one_snippet") as mock_run, \
         patch("sas_mcp_server.tools.compute.reset_cached_session", new_callable=AsyncMock) as mock_reset:
        mock_run.return_value = {"snippet_id": "1", "state": "completed", "log": "", "listing": ""}
        async with Client(mcp) as client:
            await client.call_tool("execute_sas_code", {"sas_code": "data _null_; run;"})
        mock_reset.assert_not_awaited()


async def test_execute_sas_code_passes_workspace(mcp_server_with_mock_client):
    """workspace reaches both the reset of fresh_session and the run."""
    mcp, _ = mcp_server_with_mock_client
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value="CLIENT")
    cm.__aexit__ = AsyncMock(return_value=False)
    with patch("sas_mcp_server.tools.compute.run_one_snippet") as mock_run, \
         patch("sas_mcp_server.tools.compute.reset_cached_session", new_callable=AsyncMock) as mock_reset, \
         patch("sas_mcp_server.tools.compute.make_client", return_value=cm):
        mock_run.return_value = {"snippet_id": "1", "state": "completed", "log": "", "listing": ""}
        async with Client(mcp) as client:
            tools = {t.name: t for t in await client.list_tools()}
            await client.call_tool(
                "execute_sas_code",
                {"sas_code": "data _null_; run;", "fresh_session": True, "workspace": "studyA"},
            )
        assert "workspace" not in tools["execute_sas_code"].input_schema.get("required", [])
        assert mock_reset.await_args[0][3] == "studyA"
        mock_run.assert_called_once_with(
            "data _null_; run;", "1", "test-token", html_results=True, workspace="studyA"
        )


# -----------------------------------------------------------------------
# Error / edge-path coverage
# -----------------------------------------------------------------------


async def test_upload_data_conflict_returns_structured_error(
    mcp_server_with_mock_client,
):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.post.return_value = _make_mock_response(status_code=409)
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_inline_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "MY_TABLE",
                "data": "a,b\n1,2",
            },
        )
    assert result.data["status"] == "table_already_exists"
    assert result.data["table_name"] == "MY_TABLE"
    assert result.data["caslib"] == "Public"


async def test_upload_data_from_file_path(mcp_server_with_mock_client, tmp_path):
    """file_path: the server reads the bytes off disk; nothing inline."""
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.post.return_value = _make_mock_response(
        {
            "name": "MY_TABLE",
            "rowCount": 2,
            "columnCount": 2,
            "caslibName": "Public",
            "scope": "global",
        },
        status_code=200,
    )
    csv_file = tmp_path / "data.csv"
    csv_file.write_bytes(b"a,b\n1,2\n3,4")  # exact bytes, no platform newline rewrite
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "MY_TABLE",
                "file_path": str(csv_file),
            },
        )
    # Same CAS multipart upload, with the file's bytes read server-side.
    kwargs = mock_client.post.call_args[1]
    assert kwargs["data"]["tableName"] == "MY_TABLE"
    assert kwargs["files"]["file"][1] == b"a,b\n1,2\n3,4"
    assert result.data["status"] == "success"
    assert result.data["source"] == "file_path"
    assert result.data["rows_uploaded"] == 2


async def test_upload_data_file_path_over_limit(mcp_server_with_mock_client, tmp_path, monkeypatch):
    """A file over MAX_UPLOAD_BYTES is refused before any read or Viya call."""
    from sas_mcp_server.tools import data_ops

    mcp, mock_client = mcp_server_with_mock_client
    monkeypatch.setattr(data_ops, "MAX_UPLOAD_BYTES", 16)
    big = tmp_path / "big.csv"
    big.write_bytes(b"a,b\n" + b"1,2\n" * 10)  # 44 bytes > 16
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "T",
                "file_path": str(big),
            },
        )
    assert result.data["status"] == "source_too_large"
    assert result.data["source"] == "file_path"
    assert result.data["limit_bytes"] == 16
    assert result.data["size_bytes"] == 44
    mock_client.post.assert_not_called()


async def test_upload_data_url_over_limit_by_content_length(mcp_server_with_mock_client, monkeypatch):
    """A URL whose declared Content-Length exceeds the cap is refused up front."""
    from sas_mcp_server.tools import data_ops

    mcp, mock_client = mcp_server_with_mock_client
    monkeypatch.setattr(data_ops, "MAX_UPLOAD_BYTES", 16)
    real_client = httpx.AsyncClient

    def handler(request):
        return httpx.Response(200, content=b"x" * 32)  # Content-Length: 32

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler))
    )
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "T",
                "url": "https://example.com/big.csv",
            },
        )
    assert result.data["status"] == "source_too_large"
    assert result.data["source"] == "url"
    assert result.data["size_bytes"] == 32
    mock_client.post.assert_not_called()


async def test_upload_data_url_over_limit_while_streaming(mcp_server_with_mock_client, monkeypatch):
    """Without a Content-Length, the cap is still enforced as the body streams in."""
    from sas_mcp_server.tools import data_ops

    mcp, mock_client = mcp_server_with_mock_client
    monkeypatch.setattr(data_ops, "MAX_UPLOAD_BYTES", 16)
    real_client = httpx.AsyncClient

    async def chunks():
        for _ in range(5):  # 40 bytes total, no Content-Length header
            yield b"xxxxxxxx"

    def handler(request):
        return httpx.Response(200, content=chunks())

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler))
    )
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "T",
                "url": "https://example.com/stream.csv",
            },
        )
    assert result.data["status"] == "source_too_large"
    assert result.data["source"] == "url"
    assert "size_bytes" not in result.data  # size unknown when the header is absent
    mock_client.post.assert_not_called()


async def test_upload_data_from_url_under_limit(mcp_server_with_mock_client, monkeypatch):
    """The url source streams the file and forwards the exact bytes to CAS."""
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.post.return_value = _make_mock_response(
        {"name": "T", "rowCount": 2, "columnCount": 2, "caslibName": "Public", "scope": "global"},
        status_code=200,
    )
    real_client = httpx.AsyncClient

    def handler(request):
        return httpx.Response(200, content=b"a,b\n1,2\n3,4")

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler))
    )
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "T",
                "url": "https://example.com/data.csv",
            },
        )
    kwargs = mock_client.post.call_args[1]
    assert kwargs["files"]["file"][1] == b"a,b\n1,2\n3,4"
    assert result.data["status"] == "success"
    assert result.data["source"] == "url"


async def test_upload_data_file_path_not_found(mcp_server_with_mock_client):
    """A missing file returns a structured error and never calls Viya."""
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "MY_TABLE",
                "file_path": "/no/such/file.csv",
            },
        )
    assert result.data["status"] == "file_not_found"
    mock_client.post.assert_not_called()


async def test_upload_data_requires_exactly_one_source(mcp_server_with_mock_client):
    """Zero or multiple sources is rejected before any Viya call."""
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        none = await client.call_tool(
            "upload_data",
            {"server_id": "cas1", "caslib_name": "Public", "table_name": "T"},
        )
        both = await client.call_tool(
            "upload_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "T",
                "file_path": "/tmp/x.csv",
                "url": "https://example.com/x.csv",
            },
        )
    assert none.data["status"] == "invalid_source"
    assert both.data["status"] == "invalid_source"
    assert set(both.data["provided"]) == {"file_path", "url"}
    mock_client.post.assert_not_called()


async def test_upload_data_tsv_uses_tab_delimiter(mcp_server_with_mock_client, tmp_path):
    """A .tsv file is uploaded as CSV with a tab delimiter (format auto-detected)."""
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.post.return_value = _make_mock_response({"name": "T", "rowCount": 2, "columnCount": 2}, status_code=200)
    f = tmp_path / "data.tsv"
    f.write_bytes(b"a\tb\n1\t2\n3\t4")
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_data",
            {"server_id": "cas1", "caslib_name": "Public", "table_name": "T", "file_path": str(f)},
        )
    data = mock_client.post.call_args[1]["data"]
    assert data["format"] == "csv"
    assert data["delimiter"] == "\t"
    assert mock_client.post.call_args[1]["files"]["file"][0] == "data.tsv"
    assert result.data["data_format"] == "tsv"


async def test_upload_data_excel_binary_with_sheet(mcp_server_with_mock_client, tmp_path):
    """Excel: format override, sheetName passed, sent as octet-stream binary."""
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.post.return_value = _make_mock_response({"name": "T", "rowCount": 5, "columnCount": 3}, status_code=200)
    f = tmp_path / "applicants.xlsx"
    f.write_bytes(b"PK\x03\x04 fake xlsx bytes")
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "T",
                "file_path": str(f),
                "data_format": "excel",
                "sheet_name": "Sheet1",
            },
        )
    kwargs = mock_client.post.call_args[1]
    assert kwargs["data"]["format"] == "xlsx"
    assert kwargs["data"]["sheetName"] == "Sheet1"
    assert kwargs["data"]["containsHeaderRow"] == "true"
    assert kwargs["files"]["file"][2] == "application/octet-stream"
    assert result.data["data_format"] == "xlsx"


async def test_upload_data_unknown_format(mcp_server_with_mock_client):
    """A URL with no usable extension and no data_format is rejected up front."""
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "T",
                "url": "https://example.com/download?id=42",
            },
        )
    assert result.data["status"] == "unknown_format"
    mock_client.post.assert_not_called()


async def test_upload_data_parquet_rejected_up_front(mcp_server_with_mock_client):
    """parquet isn't an uploadTable format — fail fast with guidance, no Viya call."""
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_data",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "T",
                "url": "https://example.com/data.parquet",
            },
        )
    assert result.data["status"] == "format_not_supported"
    assert result.data["data_format"] == "parquet"
    assert "path-based caslib" in result.data["message"]
    mock_client.post.assert_not_called()


async def test_promote_table_already_global_is_noop(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"state": "loaded", "scope": "global"})
    async with Client(mcp) as client:
        result = await client.call_tool(
            "promote_table_to_memory",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "MY_TABLE",
            },
        )
    assert result.data["status"] == "already_global"
    assert result.data["table"] == "Public.MY_TABLE"
    mock_client.put.assert_not_called()


async def test_promote_table_not_found(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    resp = _make_mock_response(status_code=404)
    resp.raise_for_status = MagicMock(
        side_effect=httpx.HTTPStatusError("missing", request=MagicMock(), response=MagicMock(status_code=404))
    )
    mock_client.get.return_value = resp
    async with Client(mcp) as client:
        result = await client.call_tool(
            "promote_table_to_memory",
            {
                "server_id": "cas1",
                "caslib_name": "Public",
                "table_name": "GHOST",
            },
        )
    assert result.data["status"] == "not_found"
    mock_client.put.assert_not_called()


async def test_get_job_log_no_log_uri_returns_state(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"state": "completed", "results": {}})
    async with Client(mcp) as client:
        result = await client.call_tool("get_job_log", {"job_id": "j1"})
    assert result.data == "No log available. Job state: completed"


async def test_get_job_log_error_dict_returns_message(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response(
        {
            "state": "failed",
            "results": {},
            "error": {"message": "boom"},
        }
    )
    async with Client(mcp) as client:
        result = await client.call_tool("get_job_log", {"job_id": "j1"})
    assert result.data == "Job failed: boom"


async def test_get_job_log_dot_log_fallback(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    job_resp = _make_mock_response(
        {
            "state": "completed",
            "results": {"run.log": "/files/files/LOGID"},
        }
    )
    content_resp = _make_mock_response()
    content_resp.text = "LOG CONTENT"
    original_get = mock_client.get.return_value

    def route_get(url, **kwargs):
        if "/jobExecution/jobs/j1" in url and "/content" not in url:
            return job_resp
        if "/files/files/LOGID/content" in url:
            return content_resp
        return original_get

    mock_client.get.side_effect = route_get
    async with Client(mcp) as client:
        result = await client.call_tool("get_job_log", {"job_id": "j1"})
    mock_client.get.side_effect = None
    mock_client.get.return_value = original_get
    assert result.data == "LOG CONTENT"


async def test_run_ml_project_204_returns_running(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    get_resp = _make_mock_response({"id": "p1"})
    get_resp.headers = {"etag": '"e"', "Content-Type": "application/json"}
    mock_client.get.return_value = get_resp
    mock_client.put.return_value = _make_mock_response(status_code=204)
    async with Client(mcp) as client:
        result = await client.call_tool("run_ml_project", {"project_id": "p1"})
    assert result.data == {"status": "running", "projectId": "p1"}


# -----------------------------------------------------------------------
# Compute Contexts & Libraries
# -----------------------------------------------------------------------


async def test_list_compute_contexts_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("list_compute_contexts", {})

    url = mock_client.get.call_args[0][0]
    assert url.endswith("/compute/contexts")
    params = mock_client.get.call_args[1]["params"]
    assert "start" in params
    assert "limit" in params


async def test_list_compute_libraries_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    context_resp = _make_mock_response({"items": [{"id": "test-context-id", "name": "Test Context"}]})
    libs_resp = _make_mock_response({"items": [], "count": 0})
    original_get = mock_client.get.return_value

    def route_get(url, **kwargs):
        if url.endswith("/compute/contexts"):
            return context_resp
        if "/compute/sessions/test-session-id/data" in url:
            return libs_resp
        return original_get

    mock_client.get.side_effect = route_get
    mock_client.post.return_value = _make_mock_response({"id": "test-session-id"}, status_code=201)

    async with Client(mcp) as client:
        await client.call_tool(
            "list_compute_libraries",
            {"compute_context_name": "Test Context", "limit": 25, "start": 5},
        )

    mock_client.get.side_effect = None
    mock_client.get.return_value = original_get

    calls = mock_client.get.call_args_list
    context_call = next(call for call in calls if call[0][0].endswith("/compute/contexts"))
    libs_call = next(call for call in calls if "/compute/sessions/test-session-id/data" in call[0][0])

    assert context_call[0][0].endswith("/compute/contexts")
    assert context_call[1]["params"] == {"filter": 'eq(name,"Test Context")'}

    post_url = mock_client.post.call_args[0][0]
    assert "/compute/contexts/test-context-id/sessions" in post_url
    assert mock_client.post.call_args[1]["json"]["name"] == "sas-mcp-shared"

    assert "/compute/sessions/test-session-id/data" in libs_call[0][0]
    assert libs_call[1]["params"] == {"start": 5, "limit": 25}

    # The session is cached for reuse, not torn down after the call.
    mock_client.delete.assert_not_called()


async def test_list_compute_tables_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    context_resp = _make_mock_response({"items": [{"id": "test-context-id", "name": "Test Context"}]})
    tables_resp = _make_mock_response({"items": [], "count": 0})
    original_get = mock_client.get.return_value

    def route_get(url, **kwargs):
        if url.endswith("/compute/contexts"):
            return context_resp
        if "/compute/sessions/test-session-id/data/Public" in url:
            return tables_resp
        return original_get

    mock_client.get.side_effect = route_get
    mock_client.post.return_value = _make_mock_response({"id": "test-session-id"}, status_code=201)

    async with Client(mcp) as client:
        await client.call_tool(
            "list_compute_tables",
            {
                "compute_context_name": "Test Context",
                "library_name": "Public",
                "limit": 10,
                "start": 2,
            },
        )

    mock_client.get.side_effect = None
    mock_client.get.return_value = original_get

    calls = mock_client.get.call_args_list
    context_call = next(call for call in calls if call[0][0].endswith("/compute/contexts"))
    tables_call = next(call for call in calls if "/compute/sessions/test-session-id/data/Public" in call[0][0])

    assert context_call[0][0].endswith("/compute/contexts")
    assert context_call[1]["params"] == {"filter": 'eq(name,"Test Context")'}

    post_url = mock_client.post.call_args[0][0]
    assert "/compute/contexts/test-context-id/sessions" in post_url
    assert mock_client.post.call_args[1]["json"]["name"] == "sas-mcp-shared"

    assert "/compute/sessions/test-session-id/data/Public" in tables_call[0][0]
    assert tables_call[1]["params"] == {"start": 2, "limit": 10}

    # The session is cached for reuse, not torn down after the call.
    mock_client.delete.assert_not_called()


async def test_list_compute_columns_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    context_resp = _make_mock_response({"items": [{"id": "test-context-id", "name": "Test Context"}]})
    columns_resp = _make_mock_response({"items": [], "count": 0})
    original_get = mock_client.get.return_value

    def route_get(url, **kwargs):
        if url.endswith("/compute/contexts"):
            return context_resp
        if "/compute/sessions/test-session-id/data/Public/MY_TABLE/columns" in url:
            return columns_resp
        return original_get

    mock_client.get.side_effect = route_get
    mock_client.post.return_value = _make_mock_response({"id": "test-session-id"}, status_code=201)

    async with Client(mcp) as client:
        await client.call_tool(
            "list_compute_columns",
            {
                "compute_context_name": "Test Context",
                "library_name": "Public",
                "table_name": "MY_TABLE",
                "limit": 50,
                "start": 0,
            },
        )

    mock_client.get.side_effect = None
    mock_client.get.return_value = original_get

    calls = mock_client.get.call_args_list
    context_call = next(call for call in calls if call[0][0].endswith("/compute/contexts"))
    columns_call = next(
        call for call in calls if "/compute/sessions/test-session-id/data/Public/MY_TABLE/columns" in call[0][0]
    )

    assert context_call[0][0].endswith("/compute/contexts")
    assert context_call[1]["params"] == {"filter": 'eq(name,"Test Context")'}

    post_url = mock_client.post.call_args[0][0]
    assert "/compute/contexts/test-context-id/sessions" in post_url
    assert mock_client.post.call_args[1]["json"]["name"] == "sas-mcp-shared"

    assert "/compute/sessions/test-session-id/data/Public/MY_TABLE/columns" in columns_call[0][0]
    assert columns_call[1]["params"] == {"start": 0, "limit": 50}

    # The session is cached for reuse, not torn down after the call.
    mock_client.delete.assert_not_called()


async def test_compute_session_is_reused_across_calls(mcp_server_with_mock_client):
    """Two compute tool calls reuse one session: created once, then validated."""
    mcp, mock_client = mcp_server_with_mock_client
    context_resp = _make_mock_response({"items": [{"id": "test-context-id", "name": "Test Context"}]})
    data_resp = _make_mock_response({"items": [], "count": 0})
    state_resp = _make_mock_response(status_code=200)

    def route_get(url, **kwargs):
        if url.endswith("/compute/contexts"):
            return context_resp
        if "/compute/sessions/test-session-id/state" in url:
            return state_resp
        if "/compute/sessions/test-session-id/data" in url:
            return data_resp
        return mock_client.get.return_value

    mock_client.get.side_effect = route_get
    mock_client.post.return_value = _make_mock_response({"id": "test-session-id"}, status_code=201)

    async with Client(mcp) as client:
        await client.call_tool("list_compute_libraries", {"compute_context_name": "Test Context"})
        await client.call_tool("list_compute_libraries", {"compute_context_name": "Test Context"})

    mock_client.get.side_effect = None

    # Session created exactly once despite two calls.
    session_posts = [c for c in mock_client.post.call_args_list if "/sessions" in c[0][0]]
    assert len(session_posts) == 1
    # Second call validated the cached session via its /state endpoint.
    assert any("/compute/sessions/test-session-id/state" in c[0][0] for c in mock_client.get.call_args_list)
    mock_client.delete.assert_not_called()


async def test_reset_compute_session_request(mcp_server_with_mock_client):
    """reset_compute_session deletes the cached session and reports it."""
    mcp, mock_client = mcp_server_with_mock_client
    context_resp = _make_mock_response({"items": [{"id": "test-context-id", "name": "Test Context"}]})
    data_resp = _make_mock_response({"items": [], "count": 0})

    def route_get(url, **kwargs):
        if url.endswith("/compute/contexts"):
            return context_resp
        if "/compute/sessions/test-session-id/data" in url:
            return data_resp
        return mock_client.get.return_value

    mock_client.get.side_effect = route_get
    mock_client.post.return_value = _make_mock_response({"id": "test-session-id"}, status_code=201)

    async with Client(mcp) as client:
        # Populate the cache (creates the session), then reset it.
        await client.call_tool("list_compute_libraries", {"compute_context_name": "Test Context"})
        result = await client.call_tool("reset_compute_session", {"compute_context_name": "Test Context"})

    mock_client.get.side_effect = None

    delete_url = mock_client.delete.call_args[0][0]
    assert "/compute/sessions/test-session-id" in delete_url
    assert result.data["status"] == "reset"
    assert result.data["deleted_session"] == "test-session-id"


async def test_reset_compute_session_no_active_session(mcp_server_with_mock_client):
    """Resetting when nothing is cached reports no_active_session, no delete."""
    mcp, mock_client = mcp_server_with_mock_client

    async with Client(mcp) as client:
        result = await client.call_tool("reset_compute_session", {"compute_context_name": "Test Context"})

    assert result.data["status"] == "no_active_session"
    mock_client.delete.assert_not_called()


# -----------------------------------------------------------------------
# SAS Data Governance catalog (Tier 7)
# -----------------------------------------------------------------------


async def test_catalog_search_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response(
        {
            "count": 1,
            "start": 0,
            "limit": 20,
            "items": [
                {
                    "id": "i1",
                    "type": "casTable",
                    "typeLabel": "CAS Table",
                    "name": "HMEQ",
                    "label": "HMEQ",
                    "score": 1.0,
                    "attributes": {"library": "Public", "rowCount": 5960},
                    "links": [{"rel": "resource", "href": "/dataTables/x/tables/HMEQ"}],
                }
            ],
        }
    )
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_search", {"query": "HMEQ", "limit": 20})).data

    url = mock_client.get.call_args[0][0]
    params = mock_client.get.call_args[1]["params"]
    assert url.endswith("/catalog/search")
    assert params["q"] == "HMEQ"
    assert params["indices"] == "catalog"
    assert result["items"][0]["id"] == "i1"
    assert result["items"][0]["resource_uri"] == "/dataTables/x/tables/HMEQ"
    # Enriched attributes are passed through.
    assert result["items"][0]["attributes"] == {"library": "Public", "rowCount": 5960}


async def test_catalog_search_helper_lists_facets(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response(
        {"items": [{"name": "AssetType", "type": "text", "indices": ["catalog"]}]}
    )
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_search_helper", {})).data

    assert mock_client.get.call_args[0][0].endswith("/catalog/search/facets")
    assert result["facets"][0]["name"] == "AssetType"


async def test_catalog_search_helper_suggests_values(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"items": ["Report", "CAS Table"]})
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_search_helper", {"facet": "AssetType"})).data

    url = mock_client.get.call_args[0][0]
    params = mock_client.get.call_args[1]["params"]
    assert url.endswith("/catalog/search/suggestions")
    assert params["facet"] == "AssetType"
    assert result["values"] == ["Report", "CAS Table"]


async def test_catalog_list_agents_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response(
        {
            "items": [
                {
                    "id": "a1",
                    "name": "TableBot",
                    "agentType": "DiscoveryAgent",
                    "provider": "TABLE-BOT",
                }
            ]
        }
    )
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_list_agents", {"limit": 10})).data

    assert mock_client.get.call_args[0][0].endswith("/catalog/bots")
    assert result[0]["id"] == "a1"
    assert result[0]["agentType"] == "DiscoveryAgent"


async def test_catalog_run_agent_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.put.return_value = _make_mock_response(status_code=202, text="running")
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_run_agent", {"agent_id": "a1"})).data

    url = mock_client.put.call_args[0][0]
    params = mock_client.put.call_args[1]["params"]
    assert "/catalog/bots/a1/state" in url
    assert params["value"] == "running"
    assert result["status"] == "running"
    assert result["agent_id"] == "a1"


async def test_catalog_get_agent_history_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response(
        {"items": [{"id": "r1", "status": "completed", "nAdded": 5, "nUpdated": 2}]}
    )
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_get_agent_history", {"agent_id": "a1"})).data

    assert "/catalog/bots/a1/history" in mock_client.get.call_args[0][0]
    assert result[0]["status"] == "completed"
    assert result[0]["nAdded"] == 5


async def test_catalog_run_adhoc_analysis_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.post.return_value = _make_mock_response(
        {"id": "job1", "status": "running", "name": "probe"}, status_code=201
    )
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "catalog_run_adhoc_analysis",
                {
                    "resource_uri": "/dataTables/x/tables/HMEQ",
                    "resource_type": "CASTable",
                    "name": "probe",
                },
            )
        ).data

    url = mock_client.post.call_args[0][0]
    body = mock_client.post.call_args[1]["json"]
    assert url.endswith("/catalog/bots/adhocAnalysisJobs")
    assert body["provider"] == "TABLE-BOT"
    assert body["resources"][0]["uri"] == "/dataTables/x/tables/HMEQ"
    assert body["resources"][0]["type"] == "CASTable"
    # NLP enrichment params are on by default — they populate informationPrivacy,
    # nlpTerms, nlpTags, mostImportantFields.
    assert body["jobParameters"] == {
        "identifyLanguage": "1",
        "analyzeSentiment": "1",
        "getNLPSemanticID": "1",
    }
    assert result["id"] == "job1"
    assert result["status"] == "running"


async def test_catalog_run_adhoc_analysis_infers_cas_type(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.post.return_value = _make_mock_response(
        {"id": "job2", "status": "running", "name": "probe"}, status_code=201
    )
    async with Client(mcp) as client:
        await client.call_tool(
            "catalog_run_adhoc_analysis",
            {
                "resource_uri": ("/dataTables/dataSources/cas~fs~cas-shared-default~fs~PUBLIC/tables/HMEQ"),
                "name": "probe",
            },
        )

    body = mock_client.post.call_args[1]["json"]
    # No resource_type passed — inferred from the cas~fs~ URI.
    assert body["resources"][0]["type"] == "CASMEMTable"


async def test_catalog_run_adhoc_analysis_missing_type(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "catalog_run_adhoc_analysis",
                {"resource_uri": "/files/files/abc123", "name": "probe"},
            )
        ).data

    assert result["status"] == "missing_resource_type"
    mock_client.post.assert_not_called()


async def test_catalog_find_instance_ok(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response(
        {
            "items": [
                {
                    "id": "inst1",
                    "name": "HMEQ",
                    "type": "casTable",
                    "resourceId": "/dataTables/x/tables/HMEQ",
                    "attributes": {
                        "analysisTimeStamp": "2026-06-19T00:00:00Z",
                        "informationPrivacy": "candidate",
                    },
                }
            ]
        }
    )
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "catalog_find_instance",
                {"resource_uri": "/dataTables/x/tables/HMEQ"},
            )
        ).data

    url = mock_client.get.call_args[0][0]
    params = mock_client.get.call_args[1]["params"]
    assert url.endswith("/catalog/instances")
    assert params["filter"] == 'eq(resourceId,"/dataTables/x/tables/HMEQ")'
    assert result["status"] == "ok"
    assert result["instance_id"] == "inst1"
    assert result["profiled"] is True


async def test_catalog_find_instance_not_found(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"items": []})
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_find_instance", {"resource_uri": "/dataTables/x/tables/NOPE"})).data

    assert result["status"] == "not_found"


async def test_catalog_get_adhoc_analysis_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response(
        {"id": "job1", "status": "completed", "name": "probe", "resources": []}
    )
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_get_adhoc_analysis", {"job_id": "job1"})).data

    assert mock_client.get.call_args[0][0].endswith("/catalog/bots/adhocAnalysisJobs/job1")
    assert result["status"] == "completed"
    # No resource on the job → no instance cross-check, profile not confirmed ready.
    assert result["profile_ready"] is False


async def test_catalog_get_adhoc_analysis_profile_ready(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    # First GET returns the job (terminal, with a resource); second GET resolves
    # the instance and shows the profile has landed on the asset.
    mock_client.get.side_effect = [
        _make_mock_response(
            {
                "id": "job1",
                "status": "completed",
                "name": "probe",
                "resources": [{"uri": "/dataTables/x/tables/HMEQ"}],
            }
        ),
        _make_mock_response(
            {
                "items": [
                    {
                        "id": "inst1",
                        "attributes": {
                            "analysisTimeStamp": "2026-06-19T00:00:00Z",
                            "informationPrivacy": "candidate",
                        },
                    }
                ]
            }
        ),
    ]
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_get_adhoc_analysis", {"job_id": "job1"})).data

    assert result["status"] == "completed"
    assert result["profile_ready"] is True
    assert result["instance_id"] == "inst1"
    assert result["information_privacy"] == "candidate"


async def test_catalog_get_adhoc_analysis_not_found(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    resp = _make_mock_response(status_code=404)
    resp.raise_for_status = MagicMock(
        side_effect=httpx.HTTPStatusError("404", request=MagicMock(), response=MagicMock(status_code=404))
    )
    mock_client.get.return_value = resp
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_get_adhoc_analysis", {"job_id": "gone"})).data

    assert result["status"] == "not_found"
    assert result["id"] == "gone"


async def test_catalog_download_table_profile_not_profiled(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response(
        {"attributes": {}, "resourceId": "/dataTables/x/tables/RAW", "type": "CASTable"}
    )
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_download_table_profile", {"instance_id": "t1"})).data

    assert result["status"] == "not_profiled"
    assert result["resource_uri"] == "/dataTables/x/tables/RAW"
    assert result["resource_type"] == "CASTable"
    # Only the instance was fetched — no CSV download for an unprofiled table.
    mock_client.get.assert_called_once()


async def test_catalog_download_table_profile_ok(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    instance_resp = _make_mock_response(
        {
            "attributes": {"analysisTimeStamp": "2026-06-15T00:00:00Z"},
            "resourceId": "/dataTables/x/tables/HMEQ",
            "type": "CASTable",
        }
    )
    csv_resp = _make_mock_response(text="Name,Type\nBAD,Num\n")
    original_get = mock_client.get.return_value

    def route_get(url, **kwargs):
        # The CSV download hits the collection endpoint (.../catalog/instances);
        # the instance lookup hits .../catalog/instances/{id}.
        if url.rstrip("/").endswith("/catalog/instances"):
            return csv_resp
        if "/catalog/instances/" in url:
            return instance_resp
        return original_get

    mock_client.get.side_effect = route_get
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "catalog_download_table_profile",
                {"instance_id": "t1", "level": "dataDictionaryAndProfile"},
            )
        ).data
    mock_client.get.side_effect = None

    csv_call = next(c for c in mock_client.get.call_args_list if c[0][0].rstrip("/").endswith("/catalog/instances"))
    assert csv_call[1]["params"]["level"] == "dataDictionaryAndProfile"
    assert "eq(id,'t1')" in csv_call[1]["params"]["filter"]
    assert result["status"] == "ok"
    assert "BAD" in result["csv"]


async def test_catalog_download_table_profile_by_resource_uri(
    mcp_server_with_mock_client,
):
    mcp, mock_client = mcp_server_with_mock_client
    # The resourceId lookup returns a collection; the CSV download carries `level`.
    lookup_resp = _make_mock_response(
        {
            "items": [
                {
                    "id": "inst1",
                    "attributes": {"analysisTimeStamp": "2026-06-15T00:00:00Z"},
                    "resourceId": "/dataTables/x/tables/HMEQ",
                    "type": "casTable",
                }
            ]
        }
    )
    csv_resp = _make_mock_response(text="Name,Type\nLOAN,Num\n")

    def route_get(url, **kwargs):
        if "level" in (kwargs.get("params") or {}):
            return csv_resp
        return lookup_resp

    mock_client.get.side_effect = route_get
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "catalog_download_table_profile",
                {"resource_uri": "/dataTables/x/tables/HMEQ"},
            )
        ).data
    mock_client.get.side_effect = None

    # The asset was resolved by resourceId, then the CSV download filtered by id.
    lookup_call = next(
        c for c in mock_client.get.call_args_list if "resourceId" in (c[1].get("params") or {}).get("filter", "")
    )
    assert lookup_call[1]["params"]["filter"] == ('eq(resourceId,"/dataTables/x/tables/HMEQ")')
    csv_call = next(c for c in mock_client.get.call_args_list if "level" in (c[1].get("params") or {}))
    assert "eq(id,'inst1')" in csv_call[1]["params"]["filter"]
    assert result["status"] == "ok"
    assert result["instance_id"] == "inst1"
    assert "LOAN" in result["csv"]


async def test_catalog_download_table_profile_uri_not_found(
    mcp_server_with_mock_client,
):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"items": []})
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "catalog_download_table_profile",
                {"resource_uri": "/dataTables/x/tables/NOPE"},
            )
        ).data

    assert result["status"] == "not_found"
    assert result["resource_uri"] == "/dataTables/x/tables/NOPE"


async def test_catalog_download_table_profile_missing_identifier(
    mcp_server_with_mock_client,
):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_download_table_profile", {})).data

    assert result["status"] == "missing_identifier"
    mock_client.get.assert_not_called()


_COMPUTE_READ_CALLS = {
    "list_compute_libraries": {},
    "list_compute_tables": {"library_name": "WORK"},
    "list_compute_columns": {"library_name": "WORK", "table_name": "T"},
    "get_compute_table_data": {"library_name": "WORK", "table_name": "T"},
    "query_data": {"query": "select * from WORK.T", "target": "compute"},
}


@pytest.mark.parametrize(("tool", "args"), _COMPUTE_READ_CALLS.items())
async def test_compute_read_tools_use_the_workspace_session(mcp_server_with_mock_client, tool, args):
    """A label reads that workspace's session, and no label the default one."""
    from sas_mcp_server.viya_utils import clear_session_cache

    clear_session_cache()
    mcp, mock_client = mcp_server_with_mock_client
    _stub_compute_session(mock_client)
    context = "SAS Job Execution compute context"

    async def create_session(url, **kwargs):
        # The session id is its name, so a request path shows which session it read.
        return _make_mock_response({"id": kwargs["json"]["name"]}, status_code=201)

    mock_client.post.side_effect = create_session
    submit = AsyncMock(return_value="JOB1")
    paged = AsyncMock(return_value=([], 0))
    with patch("sas_mcp_server.tools.discovery.submit_job", submit), \
         patch("sas_mcp_server.tools.discovery.wait_job", AsyncMock(return_value=("completed", "", ""))), \
         patch("sas_mcp_server.tools.discovery.get_paged_items", paged):
        async with Client(mcp) as client:
            for workspace, session in (("studyA", "sas-mcp-ws-studya"), (None, "sas-mcp-shared")):
                submit.reset_mock()
                paged.reset_mock()
                label = {"workspace": workspace} if workspace else {}
                await client.call_tool(tool, {"compute_context_name": context, **args, **label})

                paths = [c.args[0] for c in paged.await_args_list]
                assert paths
                assert all(p.startswith(f"/compute/sessions/{session}/data") for p in paths)
                assert {c.args[1] for c in submit.await_args_list} <= {session}
                assert bool(submit.await_args_list) == (tool == "query_data")
    clear_session_cache()


async def test_every_tool_with_a_compute_context_takes_a_workspace(mcp_server_with_mock_client):
    """A compute tool without ``workspace`` would silently read the default session."""
    mcp, _ = mcp_server_with_mock_client
    async with Client(mcp) as client:
        schemas = {t.name: t.input_schema for t in await client.list_tools()}
    compute = {n: s for n, s in schemas.items() if "compute_context_name" in s["properties"]}
    assert set(_COMPUTE_READ_CALLS) <= set(compute)
    for name, schema in compute.items():
        assert "workspace" in schema["properties"], name
        assert "workspace" not in schema.get("required", []), name


async def test_catalog_download_table_profile_invalid_level(
    mcp_server_with_mock_client,
):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (
            await client.call_tool(
                "catalog_download_table_profile",
                {"instance_id": "t1", "level": "bogus"},
            )
        ).data

    assert result["status"] == "invalid_level"


async def test_catalog_download_table_profile_not_found(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    resp = _make_mock_response(status_code=404)
    resp.raise_for_status = MagicMock(
        side_effect=httpx.HTTPStatusError("404", request=MagicMock(), response=MagicMock(status_code=404))
    )
    mock_client.get.return_value = resp
    async with Client(mcp) as client:
        result = (await client.call_tool("catalog_download_table_profile", {"instance_id": "missing"})).data

    assert result["status"] == "not_found"
    assert result["instance_id"] == "missing"


# -----------------------------------------------------------------------
# query_data (FedSQL) — generated program and result shaping
# -----------------------------------------------------------------------


def _stub_compute_session(mock_client):
    """Route the compute-context lookup + session create the tool needs."""
    context_resp = _make_mock_response({"items": [{"id": "ctx-id", "name": "SAS Job Execution compute context"}]})
    original_get = mock_client.get.return_value

    def route_get(url, **kwargs):
        if url.endswith("/compute/contexts"):
            return context_resp
        return original_get

    mock_client.get.side_effect = route_get
    mock_client.post.return_value = _make_mock_response({"id": "sess-id"}, status_code=201)


async def test_query_data_generates_capped_fedsql_and_shapes_rows(mcp_server_with_mock_client):
    """The submitted program wraps the query with our own LIMIT, and rows come
    from the format-stripped twin while formats come from the original."""
    mcp, mock_client = mcp_server_with_mock_client
    _stub_compute_session(mock_client)
    submitted: dict[str, str] = {}

    async def fake_submit(client, session_id, code):
        # setdefault: the tool submits a second, cleanup job afterwards.
        submitted.setdefault("code", code)
        return "JOB1"

    async def fake_wait(client, session_id, job_id, poll=2):
        return "completed", "NOTE: PROCEDURE FEDSQL used", ""

    async def fake_paged(path, client, **kwargs):
        if path.endswith("/columns"):
            return [
                {"name": "d", "type": "FLOAT", "format": {"name": "DATE9."}},
                {"name": "amt", "type": "FLOAT"},
            ], 2
        return [{"cells": [24107, 1234.5]}], 1

    with patch("sas_mcp_server.tools.discovery.submit_job", side_effect=fake_submit), \
         patch("sas_mcp_server.tools.discovery.wait_job", side_effect=fake_wait), \
         patch("sas_mcp_server.tools.discovery.get_paged_items", side_effect=fake_paged):
        async with Client(mcp) as client:
            result = await client.call_tool(
                "query_data", {"query": "select d, amt from Public.T", "limit": 5}
            )

    assert "limit 6" in submitted["code"]  # limit + 1 truncation probe
    assert "cas _mcpq" in submitted["code"] and "terminate;" in submitted["code"]
    assert result.data["columns"] == ["d", "amt"]
    assert result.data["rows"] == [{"d": "2026-01-01", "amt": 1234.5}]
    assert result.data["count"] == 1
    assert result.data["truncated"] is False
    assert result.data["column_types"] == {"d": "FLOAT", "amt": "FLOAT"}


async def test_query_data_flags_truncation_from_the_extra_row(mcp_server_with_mock_client):
    """The page is read one row long: that extra row is the only truncation
    signal, and trimming it before the read made `truncated` always False."""
    mcp, mock_client = mcp_server_with_mock_client
    _stub_compute_session(mock_client)
    asked: dict[str, int] = {}

    async def fake_paged(path, client, **kwargs):
        if path.endswith("/columns"):
            return [{"name": "a", "type": "FLOAT"}], 1
        asked["limit"] = kwargs["limit"]
        return [{"cells": [1]}, {"cells": [2]}, {"cells": [3]}], 3

    async def fake_wait(client, session_id, job_id, poll=2):
        return "completed", "", ""

    with patch("sas_mcp_server.tools.discovery.submit_job", new=AsyncMock(return_value="J")), \
         patch("sas_mcp_server.tools.discovery.wait_job", side_effect=fake_wait), \
         patch("sas_mcp_server.tools.discovery.get_paged_items", side_effect=fake_paged):
        async with Client(mcp) as client:
            result = await client.call_tool(
                "query_data", {"query": "select a from Public.T", "limit": 2}
            )

    assert asked["limit"] == 3  # limit + 1
    assert result.data["truncated"] is True
    assert result.data["count"] == 2  # the probe row is trimmed off
    assert result.data["rows"] == [{"a": 1}, {"a": 2}]


async def test_query_data_maps_a_sas_error_without_raising(mcp_server_with_mock_client):
    """A FedSQL failure becomes a structured status dict — and is detected from
    the log even though the job state says 'completed'."""
    mcp, mock_client = mcp_server_with_mock_client
    _stub_compute_session(mock_client)

    async def fake_wait(client, session_id, job_id, poll=2):
        return "completed", 'ERROR: Table "PUBLIC.NOPE" does not exist or cannot be accessed', ""

    with patch("sas_mcp_server.tools.discovery.submit_job", new=AsyncMock(return_value="J")), \
         patch("sas_mcp_server.tools.discovery.wait_job", side_effect=fake_wait):
        async with Client(mcp) as client:
            result = await client.call_tool("query_data", {"query": "select a from Public.NOPE"})

    assert result.data["status"] == "table_not_found"
    assert "PUBLIC.NOPE" in result.data["message"]


async def test_query_data_refuses_writes_before_touching_viya(mcp_server_with_mock_client):
    """The screen is pre-flight: a write verb never reaches a compute session."""
    mcp, _ = mcp_server_with_mock_client
    with patch("sas_mcp_server.tools.discovery.submit_job", new=AsyncMock()) as submit:
        async with Client(mcp) as client:
            result = await client.call_tool("query_data", {"query": "delete from Public.T"})
    assert result.data["status"] == "invalid_query"
    assert "DELETE" in result.data["message"]
    submit.assert_not_awaited()


async def test_query_data_returns_view_sql_without_executing_it(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    _stub_compute_session(mock_client)
    submitted: dict[str, str] = {}

    async def fake_submit(client, session_id, code):
        submitted.setdefault("code", code)
        return "J"

    async def fake_wait(client, session_id, job_id, poll=2):
        return "completed", "", ""

    async def fake_paged(path, client, **kwargs):
        return ([{"name": "a", "type": "CHAR"}], 1) if path.endswith("/columns") else ([], 0)

    with patch("sas_mcp_server.tools.discovery.submit_job", side_effect=fake_submit), \
         patch("sas_mcp_server.tools.discovery.wait_job", side_effect=fake_wait), \
         patch("sas_mcp_server.tools.discovery.get_paged_items", side_effect=fake_paged):
        async with Client(mcp) as client:
            result = await client.call_tool(
                "query_data", {"query": "select a from Public.T", "create_view_name": "v1"},
            )

    assert result.data["create_view_sql"] == "create view v1 as\nselect a from Public.T;"
    assert "create view" not in submitted["code"].lower()


async def test_get_compute_table_data_request(mcp_server_with_mock_client):
    """Rows come from the compute session's data API, zipped onto column names."""
    mcp, mock_client = mcp_server_with_mock_client
    context_resp = _make_mock_response({"items": [{"id": "test-context-id", "name": "Test Context"}]})
    columns_resp = _make_mock_response(
        {
            "items": [
                {"name": "Name", "type": "char", "format": {"name": "$"}},
                {"name": "Age", "type": "num", "format": {"name": "BEST"}},
            ],
            "count": 2,
        }
    )
    rows_resp = _make_mock_response(
        {"items": [{"cells": ["Alfred", "14"]}, {"cells": ["Alice", "13"]}], "count": 19}
    )
    original_get = mock_client.get.return_value

    def route_get(url, **kwargs):
        if url.endswith("/compute/contexts"):
            return context_resp
        if "/compute/sessions/test-session-id/data/SASHELP/CLASS/columns" in url:
            return columns_resp
        if "/compute/sessions/test-session-id/data/SASHELP/CLASS/rows" in url:
            return rows_resp
        return original_get

    mock_client.get.side_effect = route_get
    mock_client.post.return_value = _make_mock_response({"id": "test-session-id"}, status_code=201)

    async with Client(mcp) as client:
        result = await client.call_tool(
            "get_compute_table_data",
            {
                "compute_context_name": "Test Context",
                "library_name": "SASHELP",
                "table_name": "CLASS",
                "limit": 2,
                "start": 5,
            },
        )

    mock_client.get.side_effect = None
    mock_client.get.return_value = original_get

    rows_call = next(
        c for c in mock_client.get.call_args_list
        if "/compute/sessions/test-session-id/data/SASHELP/CLASS/rows" in c[0][0]
    )
    assert rows_call[1]["params"]["start"] == 5
    assert rows_call[1]["params"]["limit"] == 2

    assert result.data["columns"] == ["Name", "Age"]
    assert result.data["rows"] == [{"Name": "Alfred", "Age": "14"}, {"Name": "Alice", "Age": "13"}]
    assert result.data["count"] == 19
    assert result.data["truncated"] is True, "5 + 2 rows read of 19"
    assert result.data["column_types"] == {"Name": "char", "Age": "num"}


# -----------------------------------------------------------------------
# `code` is accepted for `sas_code`
# -----------------------------------------------------------------------


async def test_submit_batch_job_accepts_code_for_sas_code(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        await client.call_tool("submit_batch_job", {"code": "data alias; run;"})
    assert mock_client.post.call_args[1]["json"]["jobDefinition"]["code"] == "data alias; run;"


async def test_execute_sas_code_accepts_code_for_sas_code(mcp_server_with_mock_client):
    mcp, _ = mcp_server_with_mock_client
    run = AsyncMock(return_value={"snippet_id": "1", "state": "completed", "log": "", "listing": ""})
    with patch("sas_mcp_server.tools.compute.run_one_snippet", run):
        async with Client(mcp) as client:
            await client.call_tool("execute_sas_code", {"code": "data alias; run;", "html_results": False})
    assert run.call_args[0][0] == "data alias; run;"


async def test_workbench_execute_sas_code_accepts_code_for_sas_code():
    from fastmcp import FastMCP

    from sas_mcp_server.tools import register_tools

    mcp = FastMCP("workbench")

    async def get_token(ctx):
        return "t"

    register_tools(mcp, get_token, tiers="8")
    run = AsyncMock(return_value={"snippet_id": "1", "state": "completed", "log": "", "listing": ""})
    with patch("sas_mcp_server.tools.workbench.run_one_snippet", run):
        async with Client(mcp) as client:
            await client.call_tool("execute_sas_code", {"code": "data alias; run;"})
    assert run.call_args[0][0] == "data alias; run;"


async def test_workbench_execute_sas_code_passes_workspace():
    """The Workbench tier's execute_sas_code runs in the named workspace's session."""
    from fastmcp import FastMCP

    from sas_mcp_server.tools import register_tools

    mcp = FastMCP("workbench")

    async def get_token(ctx):
        return "t"

    register_tools(mcp, get_token, tiers="8")
    run = AsyncMock(return_value={"snippet_id": "1", "state": "completed", "log": "", "listing": ""})
    with patch("sas_mcp_server.tools.workbench.run_one_snippet", run):
        async with Client(mcp) as client:
            tools = {t.name: t for t in await client.list_tools()}
            await client.call_tool("execute_sas_code", {"sas_code": "data _null_; run;", "workspace": "studyB"})
    assert "workspace" not in tools["execute_sas_code"].input_schema.get("required", [])
    run.assert_awaited_once_with("data _null_; run;", "1", "t", html_results=True, workspace="studyB")


async def test_sas_code_and_code_together_are_refused(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = await client.call_tool(
            "submit_batch_job", {"sas_code": "data a; run;", "code": "data b; run;"}, raise_on_error=False
        )
    assert result.is_error
    mock_client.post.assert_not_called()


async def test_missing_sas_code_error_names_sas_code(mcp_server_with_mock_client):
    mcp, _ = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = await client.call_tool("submit_batch_job", {"job_name": "x"}, raise_on_error=False)
    assert result.is_error
    assert "sas_code" in result.content[0].text


async def test_code_alias_leaves_the_published_schema_alone(mcp_server_with_mock_client):
    mcp, _ = mcp_server_with_mock_client
    async with Client(mcp) as client:
        tool_map = {t.name: t for t in await client.list_tools()}
    for name in ("execute_sas_code", "submit_batch_job"):
        schema = tool_map[name].input_schema
        assert "sas_code" in schema["properties"]
        assert "code" not in schema["properties"]
        assert "sas_code" in schema["required"]


# -----------------------------------------------------------------------
# Compute sessions: list and delete
# -----------------------------------------------------------------------


def _not_found():
    missing = _make_mock_response(status_code=404)
    missing.content = b""
    missing.raise_for_status = MagicMock(
        side_effect=httpx.HTTPStatusError("404", request=MagicMock(), response=missing)
    )
    return missing


async def _warm_session(client, mock_client):
    """Make test-session-id the session this server keeps warm."""
    context_resp = _make_mock_response({"items": [{"id": "test-context-id", "name": "Test Context"}]})
    data_resp = _make_mock_response({"items": [], "count": 0})

    def route_get(url, **kwargs):
        if url.endswith("/compute/contexts"):
            return context_resp
        return data_resp

    mock_client.get.side_effect = route_get
    mock_client.post.return_value = _make_mock_response({"id": "test-session-id"}, status_code=201)
    await client.call_tool("list_compute_libraries", {"compute_context_name": "Test Context"})
    mock_client.get.side_effect = None


async def test_list_compute_sessions_request(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    sessions = _make_mock_response(
        {
            "count": 3,
            "items": [
                {
                    "id": "test-session-id",
                    "name": "sas-mcp-shared",
                    "state": "idle",
                    "owner": "alice",
                    "creationTimeStamp": "2026-11-23T09:00:00Z",
                    "serverId": "srv-1",
                    "attributes": {"homeDirectory": "/opt/sas"},
                },
                {
                    "id": "job-session",
                    "name": "Job Execution",
                    "state": "running",
                    "owner": "alice",
                    "serverId": "srv-2",
                },
            ],
        }
    )
    servers = {
        "srv-1": _make_mock_response({"id": "srv-1", "contextId": "ctx-1", "contextName": "Test Context"}),
        "srv-2": _make_mock_response(status_code=404),
    }

    def route_get(url, **kwargs):
        if url.endswith("/compute/sessions"):
            return sessions
        return servers[url.rsplit("/", 1)[1]]

    with patch("sas_mcp_server.tools.compute.resolve_user_id", AsyncMock(return_value="alice")):
        async with Client(mcp) as client:
            await _warm_session(client, mock_client)
            mock_client.get.side_effect = route_get
            result = (await client.call_tool("list_compute_sessions", {"limit": 2})).data

    listing = next(c for c in mock_client.get.call_args_list if c[0][0].endswith("/compute/sessions"))
    assert listing.kwargs["params"] == {"start": 0, "limit": 2, "filter": 'eq(owner,"alice")'}
    assert listing.kwargs["headers"]["Accept-Item"] == "application/vnd.sas.compute.session+json"
    first, second = result["sessions"]
    assert first == {
        "id": "test-session-id",
        "name": "sas-mcp-shared",
        "state": "idle",
        "owner": "alice",
        "created": "2026-11-23T09:00:00Z",
        "context_id": "ctx-1",
        "context_name": "Test Context",
        "cached_by_this_server": True,
    }
    assert second["state"] == "running"
    assert second["context_id"] is None, "a server that cannot be read leaves the context empty"
    assert second["cached_by_this_server"] is False
    assert result["count"] == 3
    assert result["has_more"] is True
    assert result["owner"] == "alice"


async def test_list_compute_sessions_of_all_users(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _make_mock_response({"count": 1, "items": [{"id": "s", "owner": "bob"}]})
    lookup = AsyncMock(return_value="alice")
    with patch("sas_mcp_server.tools.compute.resolve_user_id", lookup):
        async with Client(mcp) as client:
            result = (await client.call_tool("list_compute_sessions", {"all_users": True})).data
    assert "filter" not in mock_client.get.call_args.kwargs["params"]
    assert result["owner"] is None
    assert result["sessions"][0]["owner"] == "bob"
    lookup.assert_not_awaited()


async def test_list_compute_sessions_without_a_user_id_is_refused(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    with patch("sas_mcp_server.tools.compute.resolve_user_id", AsyncMock(return_value=None)):
        async with Client(mcp) as client:
            result = await client.call_tool("list_compute_sessions", {}, raise_on_error=False)
    assert result.is_error
    assert "all_users=true" in result.content[0].text
    mock_client.get.assert_not_called()


def _session_owned_by(owner):
    return _make_mock_response({"id": "s", "owner": owner, "state": "idle"})


async def test_delete_compute_session_ends_the_warm_session_and_forgets_it(mcp_server_with_mock_client):
    from sas_mcp_server.viya_utils import cached_session_ids

    mcp, mock_client = mcp_server_with_mock_client
    with patch("sas_mcp_server.tools.compute.resolve_user_id", AsyncMock(return_value="alice")):
        async with Client(mcp) as client:
            await _warm_session(client, mock_client)
            assert cached_session_ids() == {"test-session-id"}
            mock_client.get.return_value = _session_owned_by("alice")
            result = (await client.call_tool("delete_compute_session", {"session_id": "test-session-id"})).data

    assert mock_client.get.call_args[0][0].endswith("/compute/sessions/test-session-id")
    assert mock_client.delete.call_args[0][0].endswith("/compute/sessions/test-session-id")
    assert result == {"status": "deleted", "session_id": "test-session-id", "was_cached_session": True}
    assert cached_session_ids() == set()


async def test_delete_compute_session_refuses_another_users_session(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _session_owned_by("bob")
    with patch("sas_mcp_server.tools.compute.resolve_user_id", AsyncMock(return_value="alice")):
        async with Client(mcp) as client:
            result = (await client.call_tool("delete_compute_session", {"session_id": "job-session"})).data
    assert result["status"] == "refused"
    assert result["reason"] == "not_your_session"
    assert result["owner"] == "bob"
    assert "all_users=true" in result["message"]
    mock_client.delete.assert_not_called()


async def test_delete_compute_session_refuses_when_the_caller_is_unknown(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _session_owned_by("alice")
    with patch("sas_mcp_server.tools.compute.resolve_user_id", AsyncMock(return_value=None)):
        async with Client(mcp) as client:
            result = (await client.call_tool("delete_compute_session", {"session_id": "s"})).data
    assert result["status"] == "refused"
    mock_client.delete.assert_not_called()


async def test_delete_another_users_session_with_all_users(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    lookup = AsyncMock(return_value="alice")
    with patch("sas_mcp_server.tools.compute.resolve_user_id", lookup):
        async with Client(mcp) as client:
            result = (
                await client.call_tool("delete_compute_session", {"session_id": "job-session", "all_users": True})
            ).data
    mock_client.get.assert_not_called()
    lookup.assert_not_awaited()
    assert mock_client.delete.call_args[0][0].endswith("/compute/sessions/job-session")
    assert result["status"] == "deleted"
    assert result["was_cached_session"] is False


@pytest.mark.parametrize(("code", "expected"), [(202, "pending"), (404, "not_found")])
async def test_delete_cached_session_reports_actual_outcome(mcp_server_with_mock_client, code, expected):
    mcp, mock_client = mcp_server_with_mock_client
    with patch("sas_mcp_server.tools.compute.resolve_user_id", AsyncMock(return_value="alice")):
        async with Client(mcp) as client:
            await _warm_session(client, mock_client)
            mock_client.get.return_value = _session_owned_by("alice")
            mock_client.delete.return_value = _make_mock_response(status_code=code)
            result = (await client.call_tool("delete_compute_session", {"session_id": "test-session-id"})).data
    assert result == {"status": expected, "session_id": "test-session-id", "was_cached_session": True}


async def test_delete_compute_session_already_gone(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _not_found()
    async with Client(mcp) as client:
        result = (await client.call_tool("delete_compute_session", {"session_id": "gone"})).data
    assert result["status"] == "not_found"
    mock_client.delete.assert_not_called()


async def test_delete_compute_session_passes_other_errors_through(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    forbidden = _make_mock_response(status_code=403)
    forbidden.raise_for_status = MagicMock(
        side_effect=httpx.HTTPStatusError("403", request=MagicMock(), response=forbidden)
    )
    mock_client.delete.return_value = forbidden
    async with Client(mcp) as client:
        result = await client.call_tool(
            "delete_compute_session", {"session_id": "s", "all_users": True}, raise_on_error=False
        )
    assert result.is_error


async def test_delete_compute_session_refuses_the_fixed_session(mcp_server_with_mock_client, monkeypatch):
    from sas_mcp_server.tools import compute

    monkeypatch.setattr(compute, "COMPUTE_SESSION_ID", "0001")
    mcp, mock_client = mcp_server_with_mock_client
    async with Client(mcp) as client:
        result = (await client.call_tool("delete_compute_session", {"session_id": "0001"})).data
    assert result["status"] == "refused"
    mock_client.delete.assert_not_called()


async def test_session_limits_are_in_the_descriptions(mcp_server_with_mock_client):
    mcp, _ = mcp_server_with_mock_client
    async with Client(mcp) as client:
        tool_map = {t.name: t for t in await client.list_tools()}
    execute = tool_map["execute_sas_code"].description
    assert "one job at a time" in execute
    assert "submit_batch_job" in execute
    assert "MERGE" in execute
    assert "session of its own" in tool_map["submit_batch_job"].description


async def test_workbench_description_states_the_session_limits():
    from fastmcp import FastMCP

    from sas_mcp_server.tools import register_tools

    mcp = FastMCP("workbench")

    async def get_token(ctx):
        return "t"

    register_tools(mcp, get_token, tiers="8")
    async with Client(mcp) as client:
        tools = {t.name: t for t in await client.list_tools()}
    assert set(tools) == {"execute_sas_code", "server_status"}
    tool = tools["execute_sas_code"]
    assert "one job at a time" in tool.description
    assert "MERGE" in tool.description


# -----------------------------------------------------------------------
# get_job_status when the job record is gone
# -----------------------------------------------------------------------


async def test_get_job_status_missing_record(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    mock_client.get.return_value = _not_found()
    async with Client(mcp) as client:
        result = (await client.call_tool("get_job_status", {"job_id": "job-789"})).data
    assert result["status"] == "not_found"
    assert result["job_id"] == "job-789"
    assert "compute_sessions" not in result
    mock_client.get.assert_awaited_once()


async def test_get_job_status_passes_other_errors_through(mcp_server_with_mock_client):
    mcp, mock_client = mcp_server_with_mock_client
    forbidden = _make_mock_response(status_code=403)
    forbidden.raise_for_status = MagicMock(
        side_effect=httpx.HTTPStatusError("403", request=MagicMock(), response=forbidden)
    )
    mock_client.get.return_value = forbidden
    async with Client(mcp) as client:
        result = await client.call_tool("get_job_status", {"job_id": "job-789"}, raise_on_error=False)
    assert result.is_error
