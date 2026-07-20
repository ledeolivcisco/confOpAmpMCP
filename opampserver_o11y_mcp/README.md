# Splunk Observability Cloud Fleet MCP server

An MCP server that exposes the [Splunk Observability Cloud Client Inventory API](https://dev.splunk.com/observability/reference/api/client_inventory/latest) — the API behind OpenTelemetry Fleet Management — as tools for LLM clients such as Claude Code and Claude Desktop.

Use it to ask questions about your collector fleet in natural language: which clients are unhealthy, what configuration a given collector is actually running, which environments exist, and so on.

This project is a sibling of `opampserver_mcp` (which wraps a *local* OpAMP server) and shares its architecture, but it is fully standalone — its own `pyproject.toml`, tests, and dependencies.

> **Read-only.** The Client Inventory API has no config-push endpoint, so this server can read fleet state and effective configs but cannot modify them. Changing fleet configuration is done through Fleet Management in the Splunk UI.

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Configure

Two things are required: an API token and a realm.

| Setting | Env var | CLI flag | Default |
| --- | --- | --- | --- |
| API access token | `SPLUNK_O11Y_TOKEN` | *(none, by design)* | — **required** |
| Realm | `SPLUNK_O11Y_REALM` | `--realm` | `us0` |
| Full API base URL | `SPLUNK_O11Y_API_URL` | `--api-url` | derived from realm |
| Transport | `SPLUNK_O11Y_MCP_TRANSPORT` | `--transport` | `stdio` |
| HTTP bind host | `SPLUNK_O11Y_MCP_HOST` | `--host` | `127.0.0.1` |
| HTTP bind port | `SPLUNK_O11Y_MCP_PORT` | `--port` | `4322` |

The token is read from the environment only and has deliberately **no CLI flag**, so it cannot end up in shell history or in `ps` output. Create one under **Settings → Access Tokens** in Splunk Observability Cloud; find your realm under **Settings → Organizations**.

The base URL is derived as `https://api.{realm}.observability.splunkcloud.com/v2/fm-service/v1`. Requests authenticate with the `X-SF-TOKEN` header.

### Using a `.env` file

Copy [`.env.example`](.env.example) to `.env` and fill it in:

```bash
cp .env.example .env
```

On startup the server loads `.env` from the current directory, falling back to the project root. Pass `--env-file /path/to/.env` to point it somewhere else. Variables already exported in the environment always win over the file, so `SPLUNK_O11Y_TOKEN=... opampserver-o11y-mcp` overrides whatever the file says.

Because MCP clients launch the server with an arbitrary working directory, the project-root fallback is what makes `.env` work for a `claude mcp add` registration — otherwise pass `--env-file` or `--env` explicitly.

## Run

`pip install -e` puts the `opampserver-o11y-mcp` console script (defined under `[project.scripts]`) on the venv's `PATH`. Note the spelling: the command uses hyphens, the Python package uses underscores.

```bash
export SPLUNK_O11Y_TOKEN=<token>          # or put it in .env, see above

opampserver-o11y-mcp                                # stdio (default)
opampserver-o11y-mcp --realm eu0                    # different realm
opampserver-o11y-mcp --transport http --port 4322   # streamable HTTP at /mcp
opampserver-o11y-mcp --env-file ~/splunk.env        # settings from elsewhere
```

If the venv is not active, call the script by its full path — `.venv/bin/opampserver-o11y-mcp` — which is what the client registrations below do. `python -m opampserver_o11y_mcp` is equivalent if you prefer the module form.

Port 4322 is the default so this can run alongside `opampserver-mcp` on 4321.

## Register with a client

```bash
claude mcp add splunk-fleet --env SPLUNK_O11Y_TOKEN=<token> -- \
  /path/to/opampserver_o11y_mcp/.venv/bin/opampserver-o11y-mcp
```

Or, for the HTTP transport:

```bash
claude mcp add --transport http splunk-fleet http://127.0.0.1:4322/mcp
```

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "splunk-fleet": {
      "command": "/path/to/opampserver_o11y_mcp/.venv/bin/opampserver-o11y-mcp",
      "env": { "SPLUNK_O11Y_TOKEN": "<token>", "SPLUNK_O11Y_REALM": "us0" }
    }
  }
}
```

## Tools

| Tool | Arguments | Description |
| --- | --- | --- |
| `list_clients` | `limit`, `offset`, `healthy`, `connection_health`, `filter`, `sort_key`, `sort_dir` | Compact client summaries with health and pagination. Config bodies are omitted. |
| `get_client` | `client_id` | Full detail for one client, including the complete `component_health_map`. |
| `get_client_config` | `client_id`, `decode` | Effective configuration files for one client, decoded to text by default. |
| `batch_get_client_configs` | `client_ids`, `decode` | Configs for several clients in one call; unknown ids come back in `not_found`. |
| `list_client_metadata_values` | `key`, plus the `list_clients` filters | Distinct values a metadata key takes across the fleet. |

Filters are `"key:value"` strings matched against client metadata, e.g. `["os.type:linux", "host.name:prod-collector-01"]`. Malformed filters are rejected locally before any request is sent. `healthy` accepts `true`/`false`/`unknown`; `connection_health` accepts `active`/`inactive`.

Paging: `list_clients` returns a `pagination` object with `total_count`, `has_next` and `next_offset` — pass `next_offset` back as `offset` for the next page.

## Example prompts

- "List the unhealthy clients in my Splunk fleet and say what's failing on each."
- "Show the effective collector config for client `550e8400-e29b-41d4-a716-446655440000`."
- "Which deployment environments exist in the fleet, and how many collectors are inactive in each?"
- "Compare the configs of these three collectors and tell me what differs."

## Tests

```bash
pytest
```

The suite stubs the Client Inventory API with `httpx.MockTransport` using response payloads taken from the published OpenAPI examples, and drives the tools through a real in-memory MCP session. It runs fully offline.

For a live check against your own org (read-only, safe against production):

```bash
SPLUNK_O11Y_TOKEN=<token> SPLUNK_O11Y_REALM=us0 python scripts/smoke.py
```

It skips with a message if the token is unset.

## License

MIT
