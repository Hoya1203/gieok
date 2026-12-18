"""Meko client: REST for workspace/files, MCP for memory and search.

Both APIs need `Authorization: Bearer mko_tkn_...` and a `User-Agent`.
The key never leaves this process; nothing here logs it.
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

REST_BASE = os.getenv("MEKO_REST_URL", "https://api.mekodata.ai/api/v1")
MCP_URL = os.getenv("MEKO_MCP_URL", "https://mcp.mekodata.ai/mcp")
USER_AGENT = os.getenv("MEKO_USER_AGENT", "gieok-contextcon/0.1")


class MekoError(RuntimeError):
    pass


def _headers(api_key: str) -> dict[str, str]:
    if not api_key:
        raise MekoError("MEKO_API_KEY is not set")
    return {
        "Authorization": f"Bearer {api_key}",
        "User-Agent": USER_AGENT,
        "Content-Type": "application/json",
    }


class MekoREST:
    """REST surface: datapacks, knowledge documents, artifacts, memory promotion."""

    def __init__(self, api_key: str, base_url: str = REST_BASE, timeout: float = 30.0):
        self._key = api_key
        self._base = base_url.rstrip("/")
        self._timeout = timeout

    async def health(self) -> dict[str, Any]:
        """No key needed; proves the service is reachable."""
        async with httpx.AsyncClient(timeout=self._timeout) as c:
            r = await c.get(f"{self._base}/health", headers={"User-Agent": USER_AGENT})
        return {"status_code": r.status_code, "body": _safe_json(r)}

    async def list_datapacks(self, limit: int = 100) -> list[dict[str, Any]]:
        async with httpx.AsyncClient(timeout=self._timeout) as c:
            r = await c.get(
                f"{self._base}/datapacks",
                params={"limit": limit},
                headers=_headers(self._key),
            )
        data = _expect(r, 200)
        return data["data"]["items"]

    async def create_datapack(self, name: str, description: str = "") -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self._timeout) as c:
            r = await c.post(
                f"{self._base}/datapacks",
                json={"name": name, "description": description},
                headers=_headers(self._key),
            )
        if r.status_code == 409:
            raise MekoError(f"datapack '{name}' already exists")
        return _expect(r, 201)["data"]

    async def upload_document(
        self, datapack_id: str, filename: str, content: bytes, content_type: str = "text/markdown"
    ) -> dict[str, Any]:
        """Upload one knowledge document.

        TODO(P1): confirm the exact path and multipart field names against
        https://api.mekodata.ai/openapi.json before relying on this in the demo.
        The delete counterpart documented today is
        DELETE /datapacks/{id}/knowledge-bases/documents/{document_id}.
        """
        headers = _headers(self._key)
        headers.pop("Content-Type", None)
        async with httpx.AsyncClient(timeout=120.0) as c:
            r = await c.post(
                f"{self._base}/datapacks/{datapack_id}/knowledge-bases/documents",
                files={"file": (filename, content, content_type)},
                headers=headers,
            )
        return {"status_code": r.status_code, "body": _safe_json(r)}

    async def put_artifact(
        self, datapack_id: str, name: str, content: bytes
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=60.0) as c:
            r = await c.post(
                f"{self._base}/datapacks/{datapack_id}/artifacts",
                json={"name": name, "content": content.decode("utf-8", "replace")},
                headers=_headers(self._key),
            )
        return {"status_code": r.status_code, "body": _safe_json(r)}

    async def promote_memories(self, memory_ids: list[str]) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0) as c:
            r = await c.post(
                f"{self._base}/promote-memories",
                json={"memory_ids": memory_ids},
                headers=_headers(self._key),
            )
        return {"status_code": r.status_code, "body": _safe_json(r)}


class MekoMCP:
    """Minimal MCP streamable-HTTP client: initialize, then tools/call.

    Meko serves JSON or SSE depending on negotiation, so both are parsed.
    """

    def __init__(self, api_key: str, url: str = MCP_URL, timeout: float = 60.0):
        self._key = api_key
        self._url = url
        self._timeout = timeout
        self._session_id: str | None = None
        self._next_id = 0

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {self._key}",
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            h["Mcp-Session-Id"] = self._session_id
        if extra:
            h.update(extra)
        return h

    async def _rpc(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self._next_id += 1
        payload = {"jsonrpc": "2.0", "id": self._next_id, "method": method}
        if params is not None:
            payload["params"] = params
        async with httpx.AsyncClient(timeout=self._timeout) as c:
            async with c.stream(
                "POST", self._url, json=payload, headers=self._headers()
            ) as r:
                sid = r.headers.get("mcp-session-id")
                if sid:
                    self._session_id = sid
                body = (await r.aread()).decode("utf-8", "replace")
                status = r.status_code
        if status >= 400:
            raise MekoError(f"MCP {method} failed: {status} {body[:300]}")
        msg = _parse_mcp_body(body)
        if isinstance(msg, dict) and msg.get("error"):
            raise MekoError(f"MCP {method} error: {msg['error']}")
        return msg.get("result") if isinstance(msg, dict) else None

    async def initialize(self) -> Any:
        result = await self._rpc(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "gieok", "version": "0.1"},
            },
        )
        # notifications/initialized has no id and no response body requirement.
        try:
            await self._rpc("notifications/initialized", {})
        except MekoError:
            pass
        return result

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        if self._session_id is None:
            await self.initialize()
        return await self._rpc("tools/call", {"name": name, "arguments": arguments})

    # Convenience wrappers used by the app -------------------------------------

    async def memory_add(self, text: str, datapack_id: str, **kw: Any) -> Any:
        args = {"text": text, "datapack_id": datapack_id, **kw}
        return await self.call_tool("memory_add", args)

    async def memory_search(self, query: str, datapack_id: str, limit: int = 8) -> Any:
        return await self.call_tool(
            "memory_search", {"query": query, "datapack_id": datapack_id, "limit": limit}
        )

    async def context_search(self, query: str, datapack_id: str, limit: int = 8) -> Any:
        return await self.call_tool(
            "context_search", {"query": query, "datapack_id": datapack_id, "limit": limit}
        )


def _parse_mcp_body(body: str) -> dict[str, Any] | None:
    """Accept a plain JSON body or an SSE stream with `data:` lines."""
    body = body.strip()
    if not body:
        return None
    if body.startswith("{"):
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return None
    last: dict[str, Any] | None = None
    for line in body.splitlines():
        if line.startswith("data:"):
            chunk = line[5:].strip()
            if not chunk:
                continue
            try:
                parsed = json.loads(chunk)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                last = parsed
    return last


def _safe_json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError:
        return {"raw": r.text[:500]}


def _expect(r: httpx.Response, code: int) -> Any:
    if r.status_code != code:
        raise MekoError(f"HTTP {r.status_code}: {r.text[:300]}")
    return r.json()
