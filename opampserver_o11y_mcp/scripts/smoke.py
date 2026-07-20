"""Opt-in live smoke check against a real Splunk Observability Cloud org.

Read-only: lists a few clients, then fetches one client and its config.
Skips cleanly when SPLUNK_O11Y_TOKEN is unset.

    SPLUNK_O11Y_TOKEN=<token> SPLUNK_O11Y_REALM=us0 python scripts/smoke.py
"""
import asyncio
import os
import sys

from opampserver_o11y_mcp.client import ClientInventoryClient, SplunkO11yApiError


async def run() -> int:
    token = os.environ.get("SPLUNK_O11Y_TOKEN")
    if not token:
        print("SPLUNK_O11Y_TOKEN is not set — skipping live smoke check.")
        return 0

    target = os.environ.get("SPLUNK_O11Y_API_URL") or os.environ.get(
        "SPLUNK_O11Y_REALM", "us0"
    )
    client = ClientInventoryClient(target, token)
    print(f"Base URL: {client.base_url}\n")

    try:
        listing = await client.list_clients(limit=3)
        clients = listing.get("clients") or []
        pagination = listing.get("pagination") or {}
        print(
            f"list_clients: {len(clients)} returned of "
            f"{pagination.get('total_count', '?')} total"
        )
        for entry in clients:
            metadata = entry.get("metadata") or {}
            health = entry.get("health") or {}
            print(
                f"  {entry.get('instance_uid')}  "
                f"host={metadata.get('host.name')}  "
                f"conn={entry.get('connection_health')}  "
                f"healthy={health.get('healthy')}"
            )

        if not clients:
            print("\nNo clients in this org — nothing further to check.")
            return 0

        client_id = clients[0]["instance_uid"]
        detail = await client.get_client(client_id)
        print(f"\nget_client({client_id}): org_id={detail.get('org_id')}")

        config = await client.get_client_config(client_id)
        print(f"get_client_config: files={sorted(config)}")
    except SplunkO11yApiError as err:
        print(f"\nFAILED: {err}", file=sys.stderr)
        return 1
    finally:
        await client.aclose()

    print("\nSmoke check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
