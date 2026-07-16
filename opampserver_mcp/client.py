"""Thin async HTTP client for the OpAMP server's operator REST API.

Maps transport and HTTP failures to `OpampApiError` with actionable messages;
the MCP layer surfaces that message directly as the tool error.
"""
from typing import Any

import httpx


class OpampApiError(Exception):
    """Raised when the OpAMP admin API cannot be reached or returns an error."""


class OpampClient:
    def __init__(
        self,
        base_url: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            transport=transport,
            timeout=httpx.Timeout(10.0, connect=5.0),
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: Any | None = None,
        instance_uid: str | None = None,
    ) -> Any:
        try:
            response = await self._http.request(method, path, params=params, json=json)
        except httpx.ConnectError:
            raise OpampApiError(
                f"Cannot connect to the OpAMP server at {self.base_url} — is it "
                "running? Start it with: python -m opampserver.main"
            ) from None
        except httpx.TimeoutException:
            raise OpampApiError(
                f"OpAMP server at {self.base_url} did not respond within 10s"
            ) from None

        if response.status_code == 404 and instance_uid is not None:
            raise OpampApiError(
                f"Agent '{instance_uid}' not found. "
                "Call list_agents to see known agents."
            )
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise OpampApiError(
                f"OpAMP server returned HTTP {response.status_code}: {detail}"
            )
        return response.json()

    async def list_agents(self, *, decode: bool = False) -> list[dict]:
        return await self._request(
            "GET", "/api/agents", params={"decode": str(decode).lower()}
        )

    async def get_agent(self, instance_uid: str, *, decode: bool = True) -> dict:
        return await self._request(
            "GET",
            f"/api/agents/{instance_uid}",
            params={"decode": str(decode).lower()},
            instance_uid=instance_uid,
        )

    async def set_agent_config(
        self, instance_uid: str, files: dict[str, dict]
    ) -> dict:
        return await self._request(
            "PUT",
            f"/api/agents/{instance_uid}/config",
            json={"files": files},
            instance_uid=instance_uid,
        )

    async def delete_agent_config(self, instance_uid: str) -> dict:
        return await self._request(
            "DELETE",
            f"/api/agents/{instance_uid}/config",
            instance_uid=instance_uid,
        )
