"""MCP server exposing the OpAMP admin API (/api/agents) as tools.

Standalone process: talks to the OpAMP server over its REST API, so it needs
zero changes to (and no imports from) the `opampserver` package.
"""
from contextlib import asynccontextmanager
from typing import Any

import yaml
from mcp.server.fastmcp import FastMCP

from opampserver_mcp.client import OpampApiError, OpampClient


def _kv_list_to_dict(kv_list: list[dict] | None) -> dict:
    """Flatten proto-style key/value lists to a plain dict.

    [{"key": "service.name", "value": {"string_value": "gw"}}] -> {"service.name": "gw"}
    """
    result = {}
    for item in kv_list or []:
        value = item.get("value", {})
        # AnyValue has exactly one populated leaf (string_value, int_value, ...)
        result[item.get("key")] = next(iter(value.values()), None)
    return result


def _agent_summary(agent: dict) -> dict:
    attrs = _kv_list_to_dict(
        (agent.get("agent_description") or {}).get("identifying_attributes")
    )
    health = agent.get("health") or {}
    rcs = agent.get("remote_config_status") or {}
    return {
        "instance_uid": agent["instance_uid"],
        "service_name": attrs.get("service.name"),
        "identifying_attributes": attrs,
        "healthy": health.get("healthy"),
        "remote_config_status": rcs.get("status"),
        "remote_config_error": rcs.get("error_message") or None,
        "config_files": sorted((agent.get("effective_config") or {}).keys()),
        "first_seen_at": agent.get("first_seen_at"),
        "last_seen_at": agent.get("last_seen_at"),
    }


def create_server(
    opamp_client: OpampClient, *, host: str = "127.0.0.1", port: int = 4321
) -> FastMCP:
    @asynccontextmanager
    async def lifespan(_server: FastMCP):
        try:
            yield None
        finally:
            await opamp_client.aclose()

    mcp = FastMCP(
        "opamp",
        host=host,
        port=port,
        lifespan=lifespan,
        instructions=(
            "Tools for inspecting and configuring OpenTelemetry agents "
            "(e.g. OTel Collectors) managed by an OpAMP server. Start with "
            "list_agents to discover agents, get_agent for full detail, and "
            "set_agent_config / delete_agent_config to manage per-agent "
            "config overrides."
        ),
    )

    @mcp.tool()
    async def list_agents() -> list[dict[str, Any]]:
        """List all OpAMP agents known to the server, as compact summaries.

        Each entry has: instance_uid, service_name, identifying_attributes,
        healthy, remote_config_status (e.g. RemoteConfigStatuses_APPLIED or
        _FAILED), remote_config_error, config_files (filenames only),
        first_seen_at, last_seen_at. Use get_agent for full detail including
        config file contents.
        """
        agents = await opamp_client.list_agents(decode=False)
        return [_agent_summary(a) for a in agents]

    @mcp.tool()
    async def get_agent(instance_uid: str, decode: bool = True) -> dict[str, Any]:
        """Get full detail for one OpAMP agent by its instance_uid.

        Returns the agent description, capabilities bitmask, health tree,
        effective config, and remote-config status. With decode=True (the
        default) config file bodies are returned as plain text; with
        decode=False they are base64 (body_b64).
        """
        agent = await opamp_client.get_agent(instance_uid, decode=decode)
        agent["identifying_attributes_flat"] = _kv_list_to_dict(
            (agent.get("agent_description") or {}).get("identifying_attributes")
        )
        return agent

    @mcp.tool()
    async def set_agent_config(
        instance_uid: str, config_yaml: str, filename: str = "config.yaml"
    ) -> dict[str, Any]:
        """Push a per-agent config override (an OpenTelemetry Collector-style
        YAML document) to one agent.

        The YAML is validated before pushing; invalid YAML is rejected and
        nothing is sent. If the agent is connected over WebSocket the config
        is delivered immediately; otherwise it is delivered on the agent's
        next poll. The override replaces the agent's template-derived config
        until delete_agent_config is called.
        """
        try:
            parsed = yaml.safe_load(config_yaml)
        except yaml.YAMLError as err:
            raise OpampApiError(f"Invalid YAML, nothing was pushed: {err}") from None
        if not isinstance(parsed, dict):
            raise OpampApiError(
                "Invalid config: top-level YAML document must be a mapping "
                f"(got {type(parsed).__name__}); nothing was pushed."
            )

        # The REST API stores overrides for any uid without checking existence,
        # so pre-check to catch typos before persisting anything.
        await opamp_client.get_agent(instance_uid, decode=False)

        result = await opamp_client.set_agent_config(
            instance_uid,
            {filename: {"body": config_yaml, "content_type": "text/yaml"}},
        )
        pushed = bool(result.get("pushed_immediately"))
        return {
            "status": result.get("status", "ok"),
            "pushed_immediately": pushed,
            "note": (
                "delivered to the connected agent immediately"
                if pushed
                else "agent is offline or HTTP-polling; the config will be "
                "delivered on its next connection"
            ),
        }

    @mcp.tool()
    async def delete_agent_config(instance_uid: str) -> dict[str, Any]:
        """Remove an agent's per-instance config override.

        The agent falls back to the server's YAML templates
        (config/templates.yaml) on its next config evaluation.
        """
        await opamp_client.get_agent(instance_uid, decode=False)
        result = await opamp_client.delete_agent_config(instance_uid)
        return {
            "status": result.get("status", "ok"),
            "note": "override removed; agent falls back to templates",
        }

    return mcp
