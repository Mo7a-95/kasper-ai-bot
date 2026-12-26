"""MakeCorn API client for Kasper AI.

The provider wallet is charged by MakeCorn directly. This module does not
pretend those provider credits are end-user credits; internal billing can be
layered on after Kasper's own wallet/payment ledger is implemented.
"""
from __future__ import annotations

import os
from typing import Any

import httpx

BASE_URL = os.getenv("MAKECORN_BASE_URL", "https://www.makecorn.com/api/v1").rstrip("/")
API_KEY = os.getenv("MAKECORN_API_KEY", "").strip()


class MakeCornError(RuntimeError):
    pass


class MakeCornClient:
    def __init__(self, api_key: str | None = None, timeout: float = 45.0):
        self.api_key = (api_key or API_KEY).strip()
        if not self.api_key:
            raise MakeCornError("MAKECORN_API_KEY is not configured in Railway.")
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    async def request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.request(
                method, f"{BASE_URL}{path}", headers=self._headers(), **kwargs
            )
        try:
            payload = response.json()
        except ValueError:
            payload = {"error": response.text[:500]}
        if response.is_error:
            code = payload.get("code") or payload.get("error") or f"http_{response.status_code}"
            message = payload.get("message") or payload.get("detail") or str(code)
            raise MakeCornError(f"MakeCorn API {response.status_code}: {message}")
        if not isinstance(payload, dict):
            raise MakeCornError("Unexpected MakeCorn API response.")
        return payload

    async def account(self) -> dict[str, Any]:
        return await self.request("GET", "/account")

    async def models(self, kind: str | None = None) -> list[dict[str, Any]]:
        params = {"kind": kind} if kind else None
        data = await self.request("GET", "/models", params=params)
        return data.get("models", [])

    async def create_video(self, model_id: str, prompt: str, **settings: Any) -> dict[str, Any]:
        body = {"model": model_id, "prompt": prompt, **settings}
        return await self.request("POST", "/generations/video", json=body)

    async def create_image(self, model_id: str, prompt: str, **settings: Any) -> dict[str, Any]:
        body = {"model": model_id, "prompt": prompt, **settings}
        return await self.request("POST", "/generations/image", json=body)

    async def video_status(self, generation_id: str) -> dict[str, Any]:
        return await self.request("GET", f"/generations/video/{generation_id}")

    async def image_status(self, generation_id: str) -> dict[str, Any]:
        return await self.request("GET", f"/generations/image/{generation_id}")

    async def upload_photo(self, image_bytes: bytes, content_type: str) -> str:
        if content_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise MakeCornError("Only JPEG, PNG or WEBP photos are supported.")
        signed = await self.request(
            "POST", "/assets/presign", json={"contentType": content_type}
        )
        upload_url = signed.get("uploadUrl")
        if not upload_url:
            raise MakeCornError("MakeCorn did not return an upload URL.")
        headers = signed.get("headers") or {"Content-Type": content_type}
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.put(upload_url, content=image_bytes, headers=headers)
        if response.is_error:
            raise MakeCornError(f"Photo upload failed (HTTP {response.status_code}).")
        url = signed.get("url")
        if not url:
            raise MakeCornError("MakeCorn did not return the uploaded photo URL.")
        return url
