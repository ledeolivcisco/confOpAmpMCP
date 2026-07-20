"""Tests for the Splunk Observability Cloud fleet MCP server.

The Client Inventory API is stubbed with httpx.MockTransport (there is no
local server to run against); MCP tools are exercised through the SDK's
in-memory client session, so tool schemas and serialization are covered too.
"""
import json

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from opampserver_o11y_mcp.client import ClientInventoryClient
from opampserver_o11y_mcp.server import create_server
from tests.conftest import (
    CLIENT,
    CLIENT_ID,
    CLIENT_LIST_RESPONSE,
    CONFIG_B64,
    CONFIG_RESPONSE,
    CONFIG_YAML,
    ERROR_401,
    ERROR_404,
    OTHER_CLIENT_ID,
    REALM,
    TOKEN,
)


def _payload(result):
    """Structured payload of a successful CallToolResult."""
    assert not result.isError, result.content
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)


def _error_text(result) -> str:
    assert result.isError
    return result.content[0].text


async def _call(server, tool: str, args: dict):
    async with create_connected_server_and_client_session(
        server._mcp_server
    ) as session:
        return await session.call_tool(tool, args)


# --- happy paths ------------------------------------------------------------


async def test_list_clients_returns_compact_summaries(make_mcp_server, json_handler):
    server = make_mcp_server(json_handler(CLIENT_LIST_RESPONSE))
    payload = _payload(await _call(server, "list_clients", {}))

    assert payload["pagination"]["total_count"] == 42573
    (row,) = payload["clients"]
    assert row["instance_uid"] == CLIENT_ID
    assert row["service_name"] == "otel-collector"
    assert row["host_name"] == "prod-collector-01"
    assert row["connection_health"] == "active"
    assert row["healthy"] is True
    # Only the failing component is named; the verbose map stays in get_client.
    assert row["unhealthy_components"] == ["receiver"]
    assert "component_health_map" not in json.dumps(row)


async def test_get_client_returns_full_health_tree(make_mcp_server, json_handler):
    server = make_mcp_server(json_handler(CLIENT))
    payload = _payload(await _call(server, "get_client", {"client_id": CLIENT_ID}))

    assert payload["org_id"] == "acme-corp"
    assert payload["health"]["component_health_map"]["receiver"]["healthy"] is False


async def test_get_client_config_decodes_body(make_mcp_server, json_handler):
    server = make_mcp_server(json_handler(CONFIG_RESPONSE))
    payload = _payload(
        await _call(server, "get_client_config", {"client_id": CLIENT_ID})
    )

    assert payload["client_id"] == CLIENT_ID
    assert payload["files"]["collector.yaml"]["body"] == CONFIG_YAML
    assert payload["files"]["collector.yaml"]["content_type"] == "application/yaml"


async def test_get_client_config_decodes_base64_when_no_body_str(
    make_mcp_server, json_handler
):
    # stringify honoured but bodyStr absent — fall back to decoding body.
    response = {"collector.yaml": {"body": CONFIG_B64, "contentType": "text/yaml"}}
    server = make_mcp_server(json_handler(response))
    payload = _payload(
        await _call(server, "get_client_config", {"client_id": CLIENT_ID})
    )

    assert payload["files"]["collector.yaml"]["body"] == CONFIG_YAML


async def test_get_client_config_raw_keeps_base64(make_mcp_server, json_handler):
    server = make_mcp_server(json_handler(CONFIG_RESPONSE))
    payload = _payload(
        await _call(
            server, "get_client_config", {"client_id": CLIENT_ID, "decode": False}
        )
    )

    assert payload["files"]["collector.yaml"]["body"] == CONFIG_B64


async def test_batch_get_configs_renames_not_found(make_mcp_server, json_handler):
    response = {
        "configs": {CLIENT_ID: CONFIG_RESPONSE},
        "notFound": [OTHER_CLIENT_ID],
    }
    server = make_mcp_server(json_handler(response))
    payload = _payload(
        await _call(
            server,
            "batch_get_client_configs",
            {"client_ids": [CLIENT_ID, OTHER_CLIENT_ID]},
        )
    )

    assert payload["not_found"] == [OTHER_CLIENT_ID]
    assert payload["configs"][CLIENT_ID]["collector.yaml"]["body"] == CONFIG_YAML


async def test_batch_get_configs_sends_camel_case_body(
    make_mcp_server, json_handler, requests
):
    server = make_mcp_server(json_handler({"configs": {}, "notFound": []}))
    await _call(
        server, "batch_get_client_configs", {"client_ids": [CLIENT_ID]}
    )

    body = json.loads(requests[0].content)
    assert body == {"clientIds": [CLIENT_ID], "stringify": True}
    assert requests[0].url.path.endswith("/clients/configs:batch")


async def test_list_metadata_values(make_mcp_server, json_handler, requests):
    response = {"values": ["prod", "staging"], "pagination": {"total_count": 2}}
    server = make_mcp_server(json_handler(response))
    payload = _payload(
        await _call(
            server,
            "list_client_metadata_values",
            {"key": "deployment.environment"},
        )
    )

    assert payload["values"] == ["prod", "staging"]
    assert requests[0].url.params["key"] == "deployment.environment"


# --- request construction ---------------------------------------------------


async def test_token_header_is_sent(make_mcp_server, json_handler, requests):
    server = make_mcp_server(json_handler(CLIENT_LIST_RESPONSE))
    await _call(server, "list_clients", {})

    assert requests[0].headers["X-SF-TOKEN"] == TOKEN


async def test_realm_expands_to_api_base_url():
    client = ClientInventoryClient(REALM, TOKEN)
    assert client.base_url == (
        "https://api.us0.observability.splunkcloud.com/v2/fm-service/v1"
    )


async def test_explicit_url_is_used_verbatim():
    client = ClientInventoryClient("https://api.example.test/v1/", TOKEN)
    assert client.base_url == "https://api.example.test/v1"


async def test_repeatable_params_serialize_as_repeated_keys(
    make_mcp_server, json_handler, requests
):
    server = make_mcp_server(json_handler(CLIENT_LIST_RESPONSE))
    await _call(
        server,
        "list_clients",
        {
            "filter": ["os.type:linux", "host.name:prod-collector-01"],
            "healthy": ["false", "unknown"],
            "connection_health": ["active"],
        },
    )

    params = requests[0].url.params
    assert params.get_list("filter") == [
        "os.type:linux",
        "host.name:prod-collector-01",
    ]
    assert params.get_list("healthy") == ["false", "unknown"]
    assert params.get_list("connection_health") == ["active"]
    assert params["include_health"] == "true"


async def test_unset_optional_params_are_omitted(
    make_mcp_server, json_handler, requests
):
    server = make_mcp_server(json_handler(CLIENT_LIST_RESPONSE))
    await _call(server, "list_clients", {})

    params = requests[0].url.params
    assert "filter" not in params
    assert "healthy" not in params
    assert "sort_key" not in params


async def test_get_client_omits_include_health(
    make_mcp_server, json_handler, requests
):
    # The single-client endpoint rejects include_health.
    server = make_mcp_server(json_handler(CLIENT))
    await _call(server, "get_client", {"client_id": CLIENT_ID})

    assert "include_health" not in requests[0].url.params


# --- error contracts --------------------------------------------------------


async def test_invalid_filter_is_rejected_before_any_request(
    make_mcp_server, json_handler, requests
):
    server = make_mcp_server(json_handler(CLIENT_LIST_RESPONSE))
    text = _error_text(
        await _call(server, "list_clients", {"filter": ["no-colon-here"]})
    )

    assert "key:value" in text
    assert requests == []


async def test_401_names_the_token_env_var(make_mcp_server, json_handler):
    server = make_mcp_server(json_handler(ERROR_401, status=401))
    text = _error_text(await _call(server, "list_clients", {}))

    assert "SPLUNK_O11Y_TOKEN" in text
    assert "AUTH_TOKEN_MALFORMED" in text


async def test_403_mentions_fleet_management_access(make_mcp_server, json_handler):
    server = make_mcp_server(json_handler({"error": {"code": "FORBIDDEN"}}, 403))
    text = _error_text(await _call(server, "list_clients", {}))

    assert "Fleet Management" in text


async def test_404_points_at_list_clients(make_mcp_server, json_handler):
    server = make_mcp_server(json_handler(ERROR_404, status=404))
    text = _error_text(await _call(server, "get_client", {"client_id": CLIENT_ID}))

    assert CLIENT_ID in text
    assert "list_clients" in text


async def test_500_surfaces_the_error_envelope(make_mcp_server, json_handler):
    payload = {"error": {"code": "INTERNAL", "message": "boom"}}
    server = make_mcp_server(json_handler(payload, status=500))
    text = _error_text(await _call(server, "list_clients", {}))

    assert "HTTP 500" in text
    assert "INTERNAL: boom" in text


async def test_connect_error_mentions_the_realm(make_mcp_server):
    def _boom(request):
        raise httpx.ConnectError("nope", request=request)

    server = make_mcp_server(_boom)
    text = _error_text(await _call(server, "list_clients", {}))

    assert "api.us0.observability.splunkcloud.com" in text
    assert "realm" in text


async def test_timeout_message(make_mcp_server):
    def _slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    server = make_mcp_server(_slow)
    text = _error_text(await _call(server, "list_clients", {}))

    assert "did not respond within 30s" in text


# --- read-only guarantee ----------------------------------------------------


async def test_no_write_tools_are_exposed(make_mcp_server, json_handler):
    server = make_mcp_server(json_handler(CLIENT_LIST_RESPONSE))
    async with create_connected_server_and_client_session(
        server._mcp_server
    ) as session:
        tools = await session.list_tools()

    names = {t.name for t in tools.tools}
    assert names == {
        "list_clients",
        "get_client",
        "get_client_config",
        "batch_get_client_configs",
        "list_client_metadata_values",
    }
