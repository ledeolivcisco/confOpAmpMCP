"""Tests for the standalone MCP server (opampserver_mcp).

The real opampserver FastAPI app runs in-process behind httpx.ASGITransport
(lifespan driven by asgi-lifespan); MCP tools are exercised through the SDK's
in-memory client session.
"""
import base64
import json

import httpx
import pytest
from asgi_lifespan import LifespanManager
from mcp.shared.memory import create_connected_server_and_client_session
from opamp.v1 import opamp_pb2 as pb

from opampserver.app import create_app
from opampserver_mcp.client import OpampClient
from opampserver_mcp.server import create_server

CONFIG_YAML = "receivers:\n  otlp: {}\n"
BASE_URL = "http://opamp.test"


@pytest.fixture
async def opamp_app(tmp_path, templates_path):
    app = create_app(
        db_path=str(tmp_path / "mcp.sqlite3"), template_path=templates_path
    )
    async with LifespanManager(app):
        yield app


@pytest.fixture
def make_mcp_server(opamp_app):
    """Factory: a fresh FastMCP server per session (its lifespan closes the
    OpampClient on session teardown, so each session needs its own client)."""

    def _make():
        client = OpampClient(
            BASE_URL, transport=httpx.ASGITransport(app=opamp_app)
        )
        return create_server(client)

    return _make


async def _register_agent(opamp_app, *, with_config: bool = True) -> str:
    msg = pb.AgentToServer(sequence_num=1)
    msg.capabilities = (
        pb.AgentCapabilities_ReportsStatus | pb.AgentCapabilities_AcceptsRemoteConfig
    )
    attr = msg.agent_description.identifying_attributes.add()
    attr.key = "service.name"
    attr.value.string_value = "test-agent"
    if with_config:
        msg.effective_config.config_map.config_map[""].body = CONFIG_YAML.encode()
        msg.effective_config.config_map.config_map[""].content_type = "text/yaml"

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=opamp_app), base_url=BASE_URL
    ) as client:
        resp = await client.post(
            "/v1/opamp",
            content=msg.SerializeToString(),
            headers={"Content-Type": "application/x-protobuf"},
        )
    assert resp.status_code == 200
    s2a = pb.ServerToAgent()
    s2a.ParseFromString(resp.content)
    return s2a.instance_uid.hex()


def _payload(result):
    """Structured payload of a successful CallToolResult."""
    assert not result.isError, result.content
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)


def _error_text(result) -> str:
    assert result.isError
    return result.content[0].text


async def test_list_agents_empty(make_mcp_server):
    server = make_mcp_server()
    async with create_connected_server_and_client_session(
        server._mcp_server
    ) as session:
        result = await session.call_tool("list_agents", {})
    payload = _payload(result)
    assert payload == {"result": []} or payload == []


async def test_list_agents_compact_summary(opamp_app, make_mcp_server):
    uid = await _register_agent(opamp_app)
    server = make_mcp_server()
    async with create_connected_server_and_client_session(
        server._mcp_server
    ) as session:
        result = await session.call_tool("list_agents", {})
    payload = _payload(result)
    agents = payload["result"] if isinstance(payload, dict) else payload
    assert len(agents) == 1
    row = agents[0]
    assert row["instance_uid"] == uid
    assert row["service_name"] == "test-agent"
    assert row["config_files"] == [""]
    assert "body_b64" not in json.dumps(row)


async def test_get_agent_decoded(opamp_app, make_mcp_server):
    uid = await _register_agent(opamp_app)
    server = make_mcp_server()
    async with create_connected_server_and_client_session(
        server._mcp_server
    ) as session:
        result = await session.call_tool("get_agent", {"instance_uid": uid})
    agent = _payload(result)
    assert agent["effective_config"][""]["body"] == CONFIG_YAML
    assert agent["identifying_attributes_flat"]["service.name"] == "test-agent"


async def test_get_agent_not_found(make_mcp_server):
    server = make_mcp_server()
    async with create_connected_server_and_client_session(
        server._mcp_server
    ) as session:
        result = await session.call_tool(
            "get_agent", {"instance_uid": "deadbeef"}
        )
    text = _error_text(result)
    assert "not found" in text
    assert "list_agents" in text


async def test_set_agent_config_valid(opamp_app, make_mcp_server):
    uid = await _register_agent(opamp_app)
    new_yaml = "receivers:\n  otlp:\n    protocols:\n      grpc: {}\n"
    server = make_mcp_server()
    async with create_connected_server_and_client_session(
        server._mcp_server
    ) as session:
        result = await session.call_tool(
            "set_agent_config",
            {"instance_uid": uid, "config_yaml": new_yaml},
        )
    payload = _payload(result)
    assert payload["status"] == "ok"
    assert payload["pushed_immediately"] is False  # HTTP-registered agent
    assert "next connection" in payload["note"]

    override = await opamp_app.state.ctx.repo.get_config_override(uid)
    assert override is not None
    stored = base64.b64decode(override["config.yaml"]["body_b64"]).decode()
    assert stored == new_yaml


async def test_set_agent_config_invalid_yaml(opamp_app, make_mcp_server):
    uid = await _register_agent(opamp_app)
    server = make_mcp_server()
    async with create_connected_server_and_client_session(
        server._mcp_server
    ) as session:
        result = await session.call_tool(
            "set_agent_config",
            {"instance_uid": uid, "config_yaml": "receivers: [unclosed"},
        )
    assert "Invalid YAML" in _error_text(result)
    assert await opamp_app.state.ctx.repo.get_config_override(uid) is None


async def test_set_agent_config_non_mapping(opamp_app, make_mcp_server):
    uid = await _register_agent(opamp_app)
    server = make_mcp_server()
    async with create_connected_server_and_client_session(
        server._mcp_server
    ) as session:
        result = await session.call_tool(
            "set_agent_config",
            {"instance_uid": uid, "config_yaml": "- just\n- a\n- list\n"},
        )
    assert "must be a mapping" in _error_text(result)
    assert await opamp_app.state.ctx.repo.get_config_override(uid) is None


async def test_set_agent_config_unknown_uid(make_mcp_server):
    server = make_mcp_server()
    async with create_connected_server_and_client_session(
        server._mcp_server
    ) as session:
        result = await session.call_tool(
            "set_agent_config",
            {"instance_uid": "deadbeef", "config_yaml": "receivers: {}\n"},
        )
    assert "not found" in _error_text(result)


async def test_delete_agent_config(opamp_app, make_mcp_server):
    uid = await _register_agent(opamp_app)
    server = make_mcp_server()
    async with create_connected_server_and_client_session(
        server._mcp_server
    ) as session:
        set_result = await session.call_tool(
            "set_agent_config",
            {"instance_uid": uid, "config_yaml": "receivers: {}\n"},
        )
        assert not set_result.isError
        result = await session.call_tool(
            "delete_agent_config", {"instance_uid": uid}
        )
    payload = _payload(result)
    assert payload["status"] == "ok"
    assert "templates" in payload["note"]
    assert await opamp_app.state.ctx.repo.get_config_override(uid) is None


async def test_connection_refused_message():
    client = OpampClient("http://127.0.0.1:1")
    server = create_server(client)
    async with create_connected_server_and_client_session(
        server._mcp_server
    ) as session:
        result = await session.call_tool("list_agents", {})
    text = _error_text(result)
    assert "is it running" in text
    assert "python -m opampserver.main" in text
