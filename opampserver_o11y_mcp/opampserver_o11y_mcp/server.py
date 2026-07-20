"""MCP server exposing the Splunk Observability Cloud Client Inventory API as tools.

Standalone process: talks to Splunk Observability Cloud over HTTPS, so it shares
no code with (and imports nothing from) the local `opampserver` packages.

The Client Inventory API is read-only — there is no config-push endpoint, so
every tool here inspects fleet state rather than changing it.
"""
import base64
import binascii
import re
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.fastmcp import FastMCP

from opampserver_o11y_mcp.client import ClientInventoryClient, SplunkO11yApiError

# The API documents filter entries as "key:value".
FILTER_PATTERN = re.compile(r"^[^:]+:.*$")


def _validate_filters(filters: list[str] | None) -> None:
    """Reject malformed filters before spending a network round trip."""
    for entry in filters or []:
        if not FILTER_PATTERN.match(entry):
            raise SplunkO11yApiError(
                f"Invalid filter {entry!r}: filters must be 'key:value', "
                'e.g. "host.name:prod-collector-01". Nothing was requested.'
            )


def _client_summary(client: dict) -> dict:
    """Project one client down to the fields worth putting in a list view."""
    metadata = client.get("metadata") or {}
    health = client.get("health") or {}
    components = health.get("component_health_map") or {}
    return {
        "instance_uid": client.get("instance_uid"),
        "service_name": metadata.get("service.name"),
        "host_name": metadata.get("host.name"),
        "metadata": metadata,
        "connection_health": client.get("connection_health"),
        "healthy": health.get("healthy"),
        "status": health.get("status"),
        "last_error": health.get("last_error") or None,
        # Names only — the full component map is verbose and get_client has it.
        "unhealthy_components": sorted(
            name
            for name, component in components.items()
            if not (component or {}).get("healthy", True)
        ),
        "last_heartbeat_at": client.get("last_heartbeat_at"),
        "updated_at": client.get("updated_at"),
    }


def _decode_config(config: dict | None) -> dict:
    """Turn a {filename: {body, bodyStr, contentType}} map into readable text.

    Prefers the server-provided `bodyStr` (returned when stringify=true) and
    falls back to decoding the base64 `body`, so config bodies reach the model
    as text rather than as an opaque blob. Binary payloads keep their base64
    form under `body_b64`.
    """
    decoded: dict = {}
    for filename, entry in (config or {}).items():
        entry = entry or {}
        result: dict = {"content_type": entry.get("contentType")}
        if entry.get("bodyStr") is not None:
            result["body"] = entry["bodyStr"]
        elif entry.get("body") is not None:
            try:
                result["body"] = base64.b64decode(entry["body"]).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError, ValueError):
                result["body_b64"] = entry["body"]
        decoded[filename] = result
    return decoded


def create_server(
    inventory_client: ClientInventoryClient,
    *,
    host: str = "127.0.0.1",
    port: int = 4322,
) -> FastMCP:
    @asynccontextmanager
    async def lifespan(_server: FastMCP):
        try:
            yield None
        finally:
            await inventory_client.aclose()

    mcp = FastMCP(
        "splunk-o11y-fleet",
        host=host,
        port=port,
        lifespan=lifespan,
        instructions=(
            "Tools for inspecting OpenTelemetry collectors and agents managed by "
            "Splunk Observability Cloud's OpenTelemetry Fleet Management "
            "(Client Inventory API). Start with list_clients to discover clients "
            "and their health, get_client for one client's full detail, and "
            "get_client_config (or batch_get_client_configs for several) to read "
            "effective configuration. This API is read-only: configs can be read "
            "but not pushed or modified."
        ),
    )

    @mcp.tool()
    async def list_clients(
        limit: int = 100,
        offset: int = 0,
        healthy: list[str] | None = None,
        connection_health: list[str] | None = None,
        filter: list[str] | None = None,
        sort_key: str | None = None,
        sort_dir: str = "asc",
    ) -> dict[str, Any]:
        """List fleet clients as compact summaries, with pagination.

        Each entry has: instance_uid, service_name, host_name, metadata,
        connection_health, healthy, status, last_error, unhealthy_components
        (names only), last_heartbeat_at, updated_at. Use get_client for one
        client's full detail and get_client_config for its configuration.

        Filtering and paging:
        - filter: list of "key:value" strings matched against client metadata,
          e.g. ["host.name:prod-collector-01", "os.type:linux"]. Call
          list_client_metadata_values to discover valid values for a key.
        - healthy: subset of ["true", "false", "unknown"].
        - connection_health: subset of ["active", "inactive"].
        - sort_key: a metadata key such as "host.name"; sort_dir is "asc" or
          "desc".
        - limit defaults to 100. The returned pagination object has
          total_count, has_next and next_offset; to fetch the next page, pass
          next_offset back as offset.
        """
        _validate_filters(filter)
        payload = await inventory_client.list_clients(
            limit=limit,
            offset=offset,
            include_health=True,
            healthy=healthy,
            connection_health=connection_health,
            filter=filter,
            sort_key=sort_key,
            sort_dir=sort_dir,
        )
        return {
            "clients": [_client_summary(c) for c in payload.get("clients") or []],
            "pagination": payload.get("pagination") or {},
        }

    @mcp.tool()
    async def get_client(client_id: str) -> dict[str, Any]:
        """Get full detail for one fleet client by its instance_uid.

        Returns the client's metadata, org_id, connection_health, timestamps,
        and the complete health tree including component_health_map, which
        names each failing component and its last_error. Use
        get_client_config to see what configuration the client is running.
        """
        return await inventory_client.get_client(client_id)

    @mcp.tool()
    async def get_client_config(
        client_id: str, decode: bool = True
    ) -> dict[str, Any]:
        """Get the effective configuration files for one fleet client.

        Returns a map of filename to {body, content_type}. With decode=True
        (the default) bodies are plain text; with decode=False they are
        returned base64-encoded as body_b64. To read configs for several
        clients at once, use batch_get_client_configs instead.
        """
        config = await inventory_client.get_client_config(
            client_id, stringify=decode
        )
        return {
            "client_id": client_id,
            "files": _decode_config(config) if decode else config,
        }

    @mcp.tool()
    async def batch_get_client_configs(
        client_ids: list[str], decode: bool = True
    ) -> dict[str, Any]:
        """Get effective configurations for several fleet clients in one call.

        Prefer this over repeated get_client_config calls. Returns `configs`
        (a map of instance_uid to that client's files, same shape as
        get_client_config) and `not_found` (the requested ids that do not
        exist). Unknown ids are reported rather than raising an error.
        """
        payload = await inventory_client.batch_get_configs(
            client_ids, stringify=decode
        )
        configs = payload.get("configs") or {}
        return {
            "configs": {
                client_id: _decode_config(config) if decode else config
                for client_id, config in configs.items()
            },
            # The API returns camelCase here; everything else is snake_case.
            "not_found": payload.get("notFound") or [],
        }

    @mcp.tool()
    async def list_client_metadata_values(
        key: str,
        limit: int = 100,
        offset: int = 0,
        healthy: list[str] | None = None,
        connection_health: list[str] | None = None,
        filter: list[str] | None = None,
    ) -> dict[str, Any]:
        """List the distinct values a metadata key takes across the fleet.

        Use this to discover what to filter on before calling list_clients —
        e.g. key="deployment.environment" reveals which environments exist.
        The optional healthy / connection_health / filter arguments narrow the
        set of clients the values are drawn from and behave exactly as in
        list_clients. Returns `values` and a `pagination` object.
        """
        _validate_filters(filter)
        payload = await inventory_client.list_metadata_values(
            key,
            limit=limit,
            offset=offset,
            healthy=healthy,
            connection_health=connection_health,
            filter=filter,
        )
        return {
            "values": payload.get("values") or [],
            "pagination": payload.get("pagination") or {},
        }

    return mcp
