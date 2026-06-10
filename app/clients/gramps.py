"""Shared async Gramps Web API client — the one client all jobs use.

Lifted from osm-to-gramps (bearer token with auto re-auth on 401). This is the
consolidation centerpiece: instead of every tool hand-rolling its own Gramps
HTTP code with its own copy of the credentials, jobs import GrampsClient and it
reads the single config in app/config.py.
"""

import httpx

from ..config import CONFIG


class GrampsError(Exception):
    """Wraps any non-2xx response from Gramps Web."""


class GrampsClient:
    """Holds the bearer token; re-auths if a call returns 401."""

    def __init__(self) -> None:
        self._base = CONFIG.gramps.base_url
        self._user = CONFIG.gramps.username
        self._pass = CONFIG.gramps.password
        self._client = httpx.AsyncClient(timeout=30.0)
        self._token: str | None = None

    async def __aenter__(self) -> "GrampsClient":
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    async def _ensure_token(self) -> None:
        if self._token:
            return
        resp = await self._client.post(
            f"{self._base}/token/",
            json={"username": self._user, "password": self._pass},
        )
        if resp.status_code >= 400:
            raise GrampsError(f"Auth failed: {resp.status_code} {resp.text[:200]}")
        data = resp.json()
        token = data.get("access_token") or data.get("access")
        if not token:
            raise GrampsError(f"No token in auth response: {data}")
        self._token = token

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        await self._ensure_token()
        headers = kwargs.pop("headers", {}) or {}
        headers["Authorization"] = f"Bearer {self._token}"
        resp = await self._client.request(
            method, f"{self._base}{path}", headers=headers, **kwargs
        )
        if resp.status_code == 401:
            # Token expired — drop it and retry once.
            self._token = None
            await self._ensure_token()
            headers["Authorization"] = f"Bearer {self._token}"
            resp = await self._client.request(
                method, f"{self._base}{path}", headers=headers, **kwargs
            )
        if resp.status_code >= 400:
            raise GrampsError(f"{method} {path} → {resp.status_code}: {resp.text[:500]}")
        return resp

    async def get_place(self, handle: str) -> dict:
        resp = await self._request("GET", f"/places/{handle}")
        return resp.json()

    async def list_places(self, keys: str = "handle") -> list[dict]:
        """Page through all places, returning the requested keys per place."""
        places: list[dict] = []
        page = 1
        while True:
            resp = await self._request(
                "GET", "/places/",
                params={"pagesize": 500, "page": page, "keys": keys},
            )
            items = resp.json()
            if not isinstance(items, list) or not items:
                break
            places.extend(items)
            if len(items) < 500:
                break
            page += 1
        return places
