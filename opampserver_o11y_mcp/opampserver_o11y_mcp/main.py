"""CLI entry point for the Splunk Observability Cloud fleet MCP server.

Diagnostics go to stderr only — stdout belongs to the stdio MCP transport.
"""
import argparse
import os
import sys
from pathlib import Path

TOKEN_ENV = "SPLUNK_O11Y_TOKEN"


def load_env_file(explicit: str | None = None) -> Path | None:
    """Load settings from a .env file, without overriding the real environment.

    MCP clients launch this server with an arbitrary working directory, so cwd
    alone is not enough: fall back to the project root next to the package,
    which is where .env.example tells people to put the file. Returns the file
    that was loaded, or None.
    """
    from dotenv import load_dotenv

    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            print(f"--env-file: no such file: {path}", file=sys.stderr)
            raise SystemExit(1)
    else:
        candidates = [
            Path.cwd() / ".env",
            Path(__file__).resolve().parent.parent / ".env",
        ]
        path = next((c for c in candidates if c.is_file()), None)
        if path is None:
            return None

    # override=False: an explicitly exported var always beats the file.
    load_dotenv(path, override=False)
    return path


def main() -> None:
    try:
        from opampserver_o11y_mcp.client import ClientInventoryClient
        from opampserver_o11y_mcp.server import create_server
    except ImportError as err:
        if (getattr(err, "name", None) or "").startswith("mcp"):
            print(
                "The 'mcp' package is not installed. "
                "Run: pip install opampserver-o11y-mcp",
                file=sys.stderr,
            )
            raise SystemExit(1)
        raise

    # The .env file has to be loaded before the parser is built, because every
    # flag below takes its default from os.environ at construction time. So
    # --env-file is pre-parsed on its own.
    env_file_parser = argparse.ArgumentParser(add_help=False)
    env_file_parser.add_argument(
        "--env-file",
        metavar="PATH",
        help="Load settings from this .env file. By default ./.env or a .env "
        "in the project root is used when present. Exported environment "
        "variables always take precedence over the file.",
    )
    env_file_args, _ = env_file_parser.parse_known_args()
    loaded = load_env_file(env_file_args.env_file)
    if loaded:
        print(f"Loaded settings from {loaded}", file=sys.stderr)

    parser = argparse.ArgumentParser(
        prog="opampserver-o11y-mcp",
        description="MCP server exposing the Splunk Observability Cloud Client "
        "Inventory API (OpenTelemetry Fleet Management) as tools for LLMs.",
        parents=[env_file_parser],
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default=os.environ.get("SPLUNK_O11Y_MCP_TRANSPORT", "stdio"),
        help="MCP transport: stdio (default; for local clients like Claude "
        "Code/Desktop) or http (streamable HTTP at /mcp).",
    )
    parser.add_argument(
        "--realm",
        default=os.environ.get("SPLUNK_O11Y_REALM", "us0"),
        help="Splunk Observability Cloud realm, e.g. us0, us1, eu0 "
        "(default: us0).",
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("SPLUNK_O11Y_API_URL"),
        help="Full API base URL. Overrides --realm when given.",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("SPLUNK_O11Y_MCP_HOST", "127.0.0.1"),
        help="Bind host for --transport http (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("SPLUNK_O11Y_MCP_PORT", "4322")),
        help="Bind port for --transport http (default: 4322).",
    )
    args = parser.parse_args()

    # Deliberately env-only: a token passed as a CLI flag would land in shell
    # history and be visible in process listings.
    token = os.environ.get(TOKEN_ENV)
    if not token:
        print(
            f"{TOKEN_ENV} is not set. Export a Splunk Observability Cloud API "
            "access token, e.g.\n"
            f"    export {TOKEN_ENV}=<token>\n"
            "or put it in a .env file (copy .env.example) and pass "
            "--env-file if it is not in the current directory.\n"
            "Create one under Settings > Access Tokens in Splunk Observability "
            "Cloud.",
            file=sys.stderr,
        )
        raise SystemExit(1)

    client = ClientInventoryClient(args.api_url or args.realm, token)
    mcp = create_server(client, host=args.host, port=args.port)
    if args.transport == "http":
        print(
            f"Splunk O11y fleet MCP server: http://{args.host}:{args.port}/mcp "
            f"(proxying {client.base_url})",
            file=sys.stderr,
        )
        mcp.run(transport="streamable-http")
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
