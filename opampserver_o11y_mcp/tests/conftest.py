"""Fixtures for the Client Inventory MCP server tests.

Response payloads are copied from the examples in the Client Inventory
OpenAPI spec, so the tests assert against the shapes the real API returns.
"""
import httpx
import pytest

from opampserver_o11y_mcp.client import ClientInventoryClient
from opampserver_o11y_mcp.server import create_server

REALM = "us0"
TOKEN = "test-token"
CLIENT_ID = "550e8400-e29b-41d4-a716-446655440000"
OTHER_CLIENT_ID = "550e8400-e29b-41d4-a716-446655440001"

CONFIG_YAML = "receivers:\n  otlp: {}\n"
CONFIG_B64 = "cmVjZWl2ZXJzOgogIG90bHA6IHt9Cg=="

CLIENT = {
    "instance_uid": CLIENT_ID,
    "org_id": "acme-corp",
    "connection_health": "active",
    "created_at": "2024-01-15T10:30:00Z",
    "updated_at": "2024-01-28T14:22:35Z",
    "last_heartbeat_at": "2024-01-28T14:25:10Z",
    "metadata": {
        "host.name": "prod-collector-01",
        "os.type": "linux",
        "service.name": "otel-collector",
        "service.version": "0.95.0",
    },
    "health": {
        "healthy": True,
        "status": "running",
        "last_error": "Failed to connect to backend: connection timeout",
        "start_time_unix_nano": "1705323000000000000",
        "status_time_unix_nano": "1706447355000000000",
        "component_health_map": {
            "receiver": {
                "healthy": False,
                "last_error": "receiver-error",
                "status": "failing",
                "status_time_unix_nano": "33",
            },
            "exporter": {"healthy": True, "status": "running"},
        },
    },
}

PAGINATION = {
    "limit": 100,
    "offset": 0,
    "total_count": 42573,
    "has_next": True,
    "next_offset": 100,
}

CLIENT_LIST_RESPONSE = {"clients": [CLIENT], "pagination": PAGINATION}

CONFIG_RESPONSE = {
    "collector.yaml": {
        "body": CONFIG_B64,
        "bodyStr": CONFIG_YAML,
        "contentType": "application/yaml",
    }
}

ERROR_401 = {
    "error": {
        "code": "AUTH_TOKEN_MALFORMED",
        "message": "Credentials are malformed or unparseable",
        "details": {},
    }
}
ERROR_404 = {
    "error": {"code": "NOT_FOUND", "message": "Client not found", "details": {}}
}


@pytest.fixture
def requests() -> list[httpx.Request]:
    """Every request the client made, for asserting on headers and query."""
    return []


@pytest.fixture
def make_mcp_server(requests):
    """Factory: a fresh FastMCP server per session.

    The server's lifespan closes the HTTP client on session teardown, so each
    session needs its own client — hence a factory rather than a plain fixture.
    `handler` maps a request to an httpx.Response.
    """

    def _make(handler):
        def _record(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return handler(request)

        client = ClientInventoryClient(
            REALM, TOKEN, transport=httpx.MockTransport(_record)
        )
        return create_server(client)

    return _make


@pytest.fixture
def json_handler():
    """Build a handler returning a fixed JSON body and status."""

    def _make(payload, status: int = 200):
        return lambda _request: httpx.Response(status, json=payload)

    return _make
