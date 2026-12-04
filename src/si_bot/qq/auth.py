"""OAuth2 AppAccessToken manager for QQ Official Bot API v2."""

from __future__ import annotations

import asyncio
import time

import aiohttp


class QQAuthError(RuntimeError):
    """Raised when fetching QQ AppAccessToken fails."""


class QQTokenManager:
    """Thread/task-safe cache and automatic refresher for QQ AppAccessToken."""

    REFRESH_MARGIN_SECONDS = 120.0

    def __init__(
        self,
        session: aiohttp.ClientSession,
        app_id: str,
        client_secret: str,
        auth_url: str = "https://bots.qq.com/app/getAppAccessToken",
    ) -> None:
        self._session = session
        self._app_id = app_id
        self._client_secret = client_secret
        self._auth_url = auth_url
        self._token: str = ""
        self._expires_at: float = 0.0
        self._lock = asyncio.Lock()

    async def get_token(self, force_refresh: bool = False) -> str:
        """Return a valid access token, refreshing proactively before expiration."""
        now = time.monotonic()
        if (
            not force_refresh
            and self._token
            and now < (self._expires_at - self.REFRESH_MARGIN_SECONDS)
        ):
            return self._token

        async with self._lock:
            now = time.monotonic()
            if (
                not force_refresh
                and self._token
                and now < (self._expires_at - self.REFRESH_MARGIN_SECONDS)
            ):
                return self._token
            return await self._fetch_token()

    async def _fetch_token(self) -> str:
        if not self._app_id or not self._client_secret:
            raise QQAuthError("QQ_APP_ID and QQ_CLIENT_SECRET must be configured.")

        payload = {
            "appId": self._app_id,
            "clientSecret": self._client_secret,
        }
        async with self._session.post(
            self._auth_url,
            json=payload,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            data = await resp.json(content_type=None)
            if resp.status >= 400 or "access_token" not in data:
                raise QQAuthError(
                    f"Failed to obtain QQ access_token (status={resp.status}, body={data})"
                )

        self._token = str(data["access_token"])
        expires_in = float(data.get("expires_in", 7200))
        self._expires_at = time.monotonic() + max(expires_in, 60.0)
        return self._token
