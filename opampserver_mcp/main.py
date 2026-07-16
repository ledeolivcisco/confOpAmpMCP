"""CLI entry point for the OpAMP MCP server.

Diagnostics go to stderr only — stdout belongs to the stdio MCP transport.
"""
import argparse
import os
import sys


def main() -> None:
    try:
        from opampserver_mcp.client import OpampClient
        from opampserver_mcp.server import create_server
    except ImportError as err:
        if (getattr(err, "name", None) or "").startswith("mcp"):
            print(
                "The 'mcp' package is not installed. "
                "Run: pip install 'opampserver[mcp]'",
                file=sys.stderr,
            )
            raise SystemExit(1)
        raise

    parser = argparse.ArgumentParser(
        prog="opampserver-mcp",
        description="MCP server exposing the OpAMP admin API as tools for LLMs.",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default=os.environ.get("OPAMP_MCP_TRANSPORT", "stdio"),
        help="MCP transport: stdio (default; for local clients like Claude "
        "Code/Desktop) or http (streamable HTTP at /mcp).",
    )
    parser.add_argument(
        "--opamp-url",
        default=os.environ.get("OPAMP_BASE_URL", "http://127.0.0.1:4320"),
        help="Base URL of the OpAMP server (default: http://127.0.0.1:4320).",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("OPAMP_MCP_HOST", "127.0.0.1"),
        help="Bind host for --transport http (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("OPAMP_MCP_PORT", "4321")),
        help="Bind port for --transport http (default: 4321).",
    )
    args = parser.parse_args()

    mcp = create_server(
        OpampClient(args.opamp_url), host=args.host, port=args.port
    )
    if args.transport == "http":
        print(
            f"OpAMP MCP server: http://{args.host}:{args.port}/mcp "
            f"(proxying {args.opamp_url})",
            file=sys.stderr,
        )
        mcp.run(transport="streamable-http")
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
