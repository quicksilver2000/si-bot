"""QQ Official Bot API v2 REST client (text & Base64 media upload)."""

from __future__ import annotations

import base64
import io
import logging
import re
from typing import Any, Literal

import aiohttp
from PIL import Image

from .auth import QQTokenManager

logger = logging.getLogger(__name__)

_URL_PATTERN = re.compile(r"https?://[^\s<>()]+", re.IGNORECASE)
_MAX_BINARY_UPLOAD_BYTES = 4_500_000


def strip_urls(text: str) -> str:
    """Replace raw HTTP(S) URLs so QQ group anti-spam does not reject replies."""
    return _URL_PATTERN.sub("[链接已隐藏]", text)


def _compress_image_if_needed(image_bytes: bytes, file_name: str) -> tuple[bytes, str]:
    """Ensure uploaded image stays comfortably under QQ's 5MB binary file_data limit."""
    if len(image_bytes) <= _MAX_BINARY_UPLOAD_BYTES:
        if image_bytes.startswith(b"\xff\xd8\xff") and file_name.lower().endswith(".png"):
            return image_bytes, "card.jpg"
        return image_bytes, file_name

    with Image.open(io.BytesIO(image_bytes)) as img:
        rgb = img.convert("RGB")
        for quality in (88, 75, 60):
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=quality, optimize=True)
            data = buf.getvalue()
            if len(data) <= _MAX_BINARY_UPLOAD_BYTES:
                return data, "card.jpg"
    return image_bytes[:_MAX_BINARY_UPLOAD_BYTES], file_name


class QQApiError(RuntimeError):
    """Raised on QQ REST API errors."""


class QQRestClient:
    """Async REST client for QQ Official Bot API v2."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        token_manager: QQTokenManager,
        api_base: str = "https://api.sgroup.qq.com",
    ) -> None:
        self._session = session
        self._token_manager = token_manager
        self._api_base = api_base.rstrip("/")

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        retry_auth: bool = True,
    ) -> dict[str, Any]:
        token = await self._token_manager.get_token()
        headers = {
            "Authorization": f"QQBot {token}",
            "Content-Type": "application/json",
        }
        url = f"{self._api_base}{path}"
        async with self._session.request(
            method,
            url,
            params=params,
            json=json_body,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=30),
        ) as resp:
            if resp.status == 401 and retry_auth:
                await self._token_manager.get_token(force_refresh=True)
                return await self._request(
                    method,
                    path,
                    params=params,
                    json_body=json_body,
                    retry_auth=False,
                )

            text = await resp.text()
            if resp.status >= 400:
                raise QQApiError(f"QQ API {method} {path} failed ({resp.status}): {text}")
            if not text:
                return {}
            try:
                import json

                return json.loads(text)
            except Exception:
                return {"raw": text}

    async def get_gateway(self) -> str:
        """Fetch WebSocket gateway URL."""
        data = await self._request("GET", "/gateway")
        url = data.get("url")
        if not url:
            raise QQApiError(f"Gateway URL missing in response: {data}")
        return str(url)

    def _endpoint_prefix(self, scene: Literal["group", "c2c"], target_openid: str) -> str:
        if scene == "group":
            return f"/v2/groups/{target_openid}"
        return f"/v2/users/{target_openid}"

    async def upload_image(
        self,
        scene: Literal["group", "c2c"],
        target_openid: str,
        image_bytes: bytes,
        file_name: str = "card.png",
    ) -> str:
        """Upload image via Base64 `file_data` and return `file_info`."""
        payload_bytes, effective_name = _compress_image_if_needed(image_bytes, file_name)
        b64 = base64.b64encode(payload_bytes).decode("ascii")
        path = f"{self._endpoint_prefix(scene, target_openid)}/files"
        data = await self._request(
            "POST",
            path,
            json_body={
                "file_type": 1,
                "file_name": effective_name,
                "file_data": b64,
                "srv_send_msg": False,
            },
        )
        file_info = data.get("file_info")
        if not file_info:
            raise QQApiError(f"Missing file_info in upload response: {data}")
        return str(file_info)

    async def send_text(
        self,
        scene: Literal["group", "c2c"],
        target_openid: str,
        content: str,
        *,
        msg_id: str | None = None,
        msg_seq: int = 1,
        sanitize_urls: bool = True,
    ) -> dict[str, Any]:
        """Send plain text message (`msg_type=0`)."""
        clean_text = strip_urls(content) if (sanitize_urls and scene == "group") else content
        body: dict[str, Any] = {
            "content": clean_text,
            "msg_type": 0,
            "msg_seq": msg_seq,
        }
        if msg_id:
            body["msg_id"] = msg_id
        path = f"{self._endpoint_prefix(scene, target_openid)}/messages"
        return await self._request("POST", path, json_body=body)

    async def send_image(
        self,
        scene: Literal["group", "c2c"],
        target_openid: str,
        image_bytes: bytes,
        *,
        msg_id: str | None = None,
        msg_seq: int = 1,
        caption: str = "",
        file_name: str = "card.png",
    ) -> dict[str, Any]:
        """Upload an image and send it as rich media (`msg_type=7`)."""
        file_info = await self.upload_image(scene, target_openid, image_bytes, file_name=file_name)
        body: dict[str, Any] = {
            "msg_type": 7,
            "media": {"file_info": file_info},
            "msg_seq": msg_seq,
        }
        if caption:
            body["content"] = strip_urls(caption) if scene == "group" else caption
        if msg_id:
            body["msg_id"] = msg_id
        path = f"{self._endpoint_prefix(scene, target_openid)}/messages"
        return await self._request("POST", path, json_body=body)

    # === Custom Menu & Command Panels ===

    async def get_menu(self) -> dict[str, Any]:
        """Fetch global C2C custom menu configuration (`GET /v2/menu`)."""
        return await self._request("GET", "/v2/menu")

    async def put_menu(self, items: list[dict[str, Any]]) -> dict[str, Any]:
        """Overwrite global C2C custom menu (`PUT /v2/menu`)."""
        return await self._request("PUT", "/v2/menu", json_body={"menu": {"items": items}})

    async def list_panels(self, scope: str, limit: int = 20) -> list[dict[str, Any]]:
        """List command panels for a scope (`group` | `c2c` | `channel` | `dm`)."""
        data = await self._request(
            "GET",
            "/v2/panels",
            params={"scope": scope, "limit": limit},
        )
        panels = data.get("panels") or data.get("list") or []
        return [p for p in panels if isinstance(p, dict)]

    async def create_panel(
        self,
        scope: str,
        items: list[dict[str, Any]],
        *,
        remark: str,
        target_type: str = "all",
    ) -> dict[str, Any]:
        """Create a command panel (`POST /v2/panels`)."""
        return await self._request(
            "POST",
            "/v2/panels",
            json_body={
                "scope": scope,
                "target_type": target_type,
                "panel": {"remark": remark, "items": items},
            },
        )

    async def update_panel(
        self,
        panel_id: str,
        items: list[dict[str, Any]],
        *,
        remark: str,
    ) -> dict[str, Any]:
        """Update an existing command panel (`PUT /v2/panels/{panel_id}`)."""
        return await self._request(
            "PUT",
            f"/v2/panels/{panel_id}",
            json_body={"panel": {"remark": remark, "items": items}},
        )
