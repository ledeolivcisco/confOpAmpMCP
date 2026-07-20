"""Thin async HTTP client for the Splunk Observability Cloud Client Inventory API.

Maps transport and HTTP failures to `SplunkO11yApiError` with actionable
messages; the MCP layer surfaces that message directly as the tool error.

API reference:
https://dev.splunk.com/observability/reference/api/client_inventory/latest
"""
from typing import Any

import httpx

API_URL_TEMPLATE = "https://api.{realm}.observability.splunkcloud.com/v2/fm-service/v1"


class SplunkO11yApiError(Exception):
    """Raised when the Client Inventory API cannot be reached or returns an error."""


def _clean_params(params: dict) -> dict:
    """Drop unset params and normalize booleans to the API's lowercase form.

    Empty lists are dropped too, so an unused repeatable filter never turns
    into a query key at all (which the API would reject as a bad pattern).
    """
    cleaned: dict = {}
    for key, value in params.items():
        if value is None or value == []:
            continue
        cleaned[key] = str(value).lower() if isinstance(value, bool) else value
    return cleaned


class ClientInventoryClient:
    def __init__(
        self,
        realm_or_url: str,
        token: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if realm_or_url.startswith(("http://", "https://")):
            self.base_url = realm_or_url.rstrip("/")
        else:
            self.base_url = API_URL_TEMPLATE.format(realm=realm_or_url)
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"X-SF-TOKEN": token},
            transport=transport,
            # Generous next to the local-server client: this is a round trip to
            # a cloud API, and list calls can page over large fleets.
            timeout=httpx.Timeout(30.0, connect=10.0),
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    def _error_detail(self, response: httpx.Response) -> str:
        """Unwrap Splunk's {"error": {"code", "message"}} envelope."""
        try:
            error = response.json().get("error") or {}
        except ValueError:
            return response.text
        code, message = error.get("code"), error.get("message")
        if code and message:
            return f"{code}: {message}"
        return code or message or response.text

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: Any | None = None,
        client_id: str | None = None,
    ) -> Any:
        try:
            response = await self._http.request(method, path, params=params, json=json)
        except httpx.ConnectError:
            raise SplunkO11yApiError(
                f"Cannot reach Splunk Observability Cloud at {self.base_url} — "
                "check that the realm is correct and that you have network access."
            ) from None
        except httpx.TimeoutException:
            raise SplunkO11yApiError(
                f"Splunk Observability Cloud at {self.base_url} did not respond "
                "within 30s"
            ) from None

        if response.status_code == 401:
            raise SplunkO11yApiError(
                f"Splunk rejected the API token (HTTP 401: "
                f"{self._error_detail(response)}). Check SPLUNK_O11Y_TOKEN — it "
                "must be a valid API access token for this realm."
            )
        if response.status_code == 403:
            raise SplunkO11yApiError(
                f"Splunk denied access (HTTP 403: {self._error_detail(response)}). "
                "The token may lack Fleet Management access, or OpenTelemetry "
                "Fleet Management may not be enabled for this organization."
            )
        if response.status_code == 404 and client_id is not None:
            raise SplunkO11yApiError(
                f"Client '{client_id}' not found. "
                "Call list_clients to see known clients."
            )
        if response.status_code >= 400:
            raise SplunkO11yApiError(
                f"Splunk API returned HTTP {response.status_code}: "
                f"{self._error_detail(response)}"
            )
        return response.json()

    async def list_clients(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        include_health: bool = True,
        healthy: list[str] | None = None,
        connection_health: list[str] | None = None,
        filter: list[str] | None = None,
        sort_key: str | None = None,
        sort_dir: str | None = None,
    ) -> dict:
        # httpx expands list values into repeated query keys, which is what the
        # API expects for healthy/connection_health/filter.
        return await self._request(
            "GET",
            "/clients",
            params=_clean_params(
                {
                    "limit": limit,
                    "offset": offset,
                    "include_health": include_health,
                    "healthy": healthy,
                    "connection_health": connection_health,
                    "filter": filter,
                    "sort_key": sort_key,
                    "sort_dir": sort_dir,
                }
            ),
        )

    async def get_client(self, client_id: str) -> dict:
        # This endpoint does not accept include_health.
        return await self._request(
            "GET", f"/clients/{client_id}", client_id=client_id
        )

    async def get_client_config(
        self, client_id: str, *, stringify: bool = True
    ) -> dict:
        return await self._request(
            "GET",
            f"/clients/{client_id}/config",
            params=_clean_params({"stringify": stringify}),
            client_id=client_id,
        )

    async def batch_get_configs(
        self, client_ids: list[str], *, stringify: bool = True
    ) -> dict:
        return await self._request(
            "POST",
            "/clients/configs:batch",
            json={"clientIds": client_ids, "stringify": stringify},
        )

    async def list_metadata_values(
        self,
        key: str,
        *,
        limit: int = 100,
        offset: int = 0,
        healthy: list[str] | None = None,
        connection_health: list[str] | None = None,
        filter: list[str] | None = None,
    ) -> dict:
        return await self._request(
            "GET",
            "/clients/metadata/values",
            params=_clean_params(
                {
                    "key": key,
                    "limit": limit,
                    "offset": offset,
                    "healthy": healthy,
                    "connection_health": connection_health,
                    "filter": filter,
                }
            ),
        )
