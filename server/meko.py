"""Meko client: MCP for datapacks, memory, traces; REST for health only.

Everything here was verified against the live Meko Cloud API on 2026-12-18
(agent `gieok_demo`, free tier). Two facts shape the code:

* **Every MCP tool call needs a `conversation_id`.** It is the trace parent, so
  the client opens one conversation per agent (`conversation_create`, deduped
  with a stable `session_id`) and reuses it for every write, search and
  promotion. Without it Meko answers `conversation_id_required` even for tools
  whose schema lists it as optional.
* **`memory_add` returns the platform memory id** under `results[0].id`; that
  id is what `memory_promote` needs to lift a learning into shared memory.

The key never leaves this process; nothing here logs it.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
from typing import Any

import httpx

REST_BASE = os.getenv("MEKO_REST_URL", "https://api.mekodata.ai/api/v1")
MCP_URL = os.getenv("MEKO_MCP_URL", "https://mcp.mekodata.ai/mcp")
USER_AGENT = os.getenv("MEKO_USER_AGENT", "gieok-contextcon/0.2")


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
    """The one REST call the demo needs: reachability without a key."""

    def __init__(self, api_key: str = "", base_url: str = REST_BASE, timeout: float = 20.0):
        self._key = api_key
        self._base = base_url.rstrip("/")
        self._timeout = timeout

    async def health(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self._timeout) as c:
            r = await c.get(f"{self._base}/health", headers={"User-Agent": USER_AGENT})
        return {"status_code": r.status_code, "body": _safe_json(r)}


class MekoMCP:
    """Minimal MCP streamable-HTTP client: initialize, then tools/call.

    Meko answers with an SSE stream (`event: message` + `data: {...}`), and
    occasionally with plain JSON, so both are parsed.
    """

    def __init__(self, api_key: str, url: str = MCP_URL, timeout: float = 60.0):
        self._key = api_key
        self._url = url
        self._timeout = timeout
        self._session_id: str | None = None
        self._next_id = 0
        self._conversations: dict[str, str] = {}
        self._lock = asyncio.Lock()

    # -- transport -------------------------------------------------------------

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
        """One retry on a transient failure keeps a slow host from losing Meko.

        A free Render instance occasionally drops a connection mid-request; the
        demo should ride that out instead of flipping the whole session to the
        local store. 429/5xx and network errors retry once after a short pause.
        """
        last: Exception | None = None
        for attempt in (1, 2):
            self._next_id += 1
            payload = {"jsonrpc": "2.0", "id": self._next_id, "method": method}
            if params is not None:
                payload["params"] = params
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as c:
                    r = await c.post(self._url, json=payload, headers=self._headers())
                    sid = r.headers.get("mcp-session-id")
                    if sid:
                        self._session_id = sid
            except httpx.HTTPError as exc:
                last = exc
                if attempt == 2:
                    raise MekoError(f"MCP {method} network error: {exc}") from exc
                await asyncio.sleep(1.5)
                self._session_id = None
                continue
            if r.status_code == 429 or r.status_code >= 500:
                last = MekoError(f"{r.status_code}: {r.text[:200]}")
                if attempt == 2:
                    raise last
                await asyncio.sleep(1.5)
                continue
            if r.status_code >= 400:
                raise MekoError(f"MCP {method} failed: {r.status_code} {r.text[:300]}")
            break
        if last is not None and r is None:
            raise MekoError(f"MCP {method} failed: {last}")
        msg = _parse_mcp_body(r.text)
        if isinstance(msg, dict) and msg.get("error"):
            raise MekoError(f"MCP {method} error: {msg['error']}")
        return msg.get("result") if isinstance(msg, dict) else None

    async def initialize(self) -> Any:
        result = await self._rpc(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "gieok", "version": "0.2"},
            },
        )
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as c:
                await c.post(
                    self._url,
                    json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                    headers=self._headers(),
                )
        except httpx.HTTPError:
            pass
        return result

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        if self._session_id is None:
            await self.initialize()
        result = await self._rpc("tools/call", {"name": name, "arguments": arguments})
        return _tool_payload(result)

    # -- conversations ---------------------------------------------------------

    async def conversation_for(
        self, agent_id: str = "gieok_demo", title: str = "Gieok", session_id: str = "gieok-demo"
    ) -> str:
        """Open (or reuse) one Meko conversation for this agent.

        `session_id` is Meko's dedupe key: the same stable value reconnects the
        same conversation instead of piling up duplicates across runs.
        """
        if agent_id in self._conversations:
            return self._conversations[agent_id]
        async with self._lock:
            if agent_id in self._conversations:
                return self._conversations[agent_id]
            payload = await self.call_tool(
                "conversation_create",
                {
                    "agent_id": agent_id,
                    "title": title,
                    "session_id": f"{session_id}:{agent_id}",
                },
            )
            conv = (payload or {}).get("id") if isinstance(payload, dict) else None
            if not conv:
                raise MekoError(f"conversation_create returned no id: {str(payload)[:200]}")
            self._conversations[agent_id] = conv
            return conv

    # -- datapacks -------------------------------------------------------------

    async def list_datapacks(self, conversation_id: str) -> list[dict[str, Any]]:
        payload = await self.call_tool("datapack_list", {"conversation_id": conversation_id})
        return _as_list(payload, "datapacks")

    async def create_datapack(
        self, name: str, description: str = "", conversation_id: str = ""
    ) -> dict[str, Any]:
        payload = await self.call_tool(
            "datapack_create",
            {"name": name, "description": description, "conversation_id": conversation_id},
        )
        return payload if isinstance(payload, dict) else {}

    # -- memory ----------------------------------------------------------------

    async def memory_add(
        self,
        text: str,
        datapack_id: str,
        agent_id: str = "gieok_planner",
        conversation_id: str = "",
    ) -> dict[str, Any]:
        payload = await self.call_tool(
            "memory_add",
            {
                "text": text,
                "datapack_id": datapack_id,
                "agent_id": agent_id,
                "conversation_id": conversation_id,
            },
        )
        return payload if isinstance(payload, dict) else {}

    async def memory_search(
        self,
        query: str,
        datapack_id: str,
        limit: int = 8,
        agent_id: str = "gieok_planner",
        conversation_id: str = "",
    ) -> dict[str, Any]:
        payload = await self.call_tool(
            "memory_search",
            {
                "query": query,
                "datapack_id": datapack_id,
                "limit": limit,
                "agent_id": agent_id,
                "conversation_id": conversation_id,
            },
        )
        return payload if isinstance(payload, dict) else {}

    async def memory_promote(
        self, memory_ids: list[str], datapack_id: str = "", conversation_id: str = ""
    ) -> dict[str, Any]:
        payload = await self.call_tool(
            "memory_promote",
            {
                "memory_ids": memory_ids,
                "datapack_id": datapack_id or None,
                "conversation_id": conversation_id,
            },
        )
        return payload if isinstance(payload, dict) else {}

    # -- files -----------------------------------------------------------------

    async def artifact_put(
        self,
        filename: str,
        content: bytes,
        datapack_id: str = "",
        conversation_id: str = "",
        content_type: str = "text/markdown",
    ) -> dict[str, Any]:
        payload = await self.call_tool(
            "artifact_put",
            {
                "filename": filename,
                "content_base64": base64.b64encode(content).decode("ascii"),
                "content_type": content_type,
                "datapack_id": datapack_id or None,
                "conversation_id": conversation_id,
            },
        )
        return payload if isinstance(payload, dict) else {}

    async def upload_knowledge(
        self,
        filename: str,
        content: bytes,
        datapack_id: str = "",
        conversation_id: str = "",
    ) -> dict[str, Any]:
        """Two steps, exactly as Meko signs it: presign, then an S3 form POST.

        Meko returns a presigned **POST policy** (`url` + `fields`), not a PUT
        URL. The policy pins the exact byte length and the SHA-256 checksum, so
        the fields must be sent verbatim and the file last; a plain PUT answers
        403 SignatureDoesNotMatch.
        """
        payload = await self.call_tool(
            "knowledgebase_upload_document",
            {
                "filename": filename,
                "size": len(content),
                "content_hash": hashlib.sha256(content).hexdigest(),
                "content_head_base64": base64.b64encode(content[:3072]).decode("ascii"),
                "datapack_id": datapack_id or None,
                "conversation_id": conversation_id,
            },
        )
        if not isinstance(payload, dict) or not payload.get("url"):
            return {"ok": False, "step": "presign", "payload": payload}
        if payload.get("already_uploaded"):
            return {"ok": True, "step": "cached", "key": payload.get("key")}
        fields = {str(k): str(v) for k, v in (payload.get("fields") or {}).items()}
        async with httpx.AsyncClient(timeout=180.0) as c:
            post = await c.post(
                payload["url"],
                data=fields,
                files={"file": (filename, content, "text/markdown")},
            )
        return {
            "ok": post.status_code in (200, 201, 204),
            "step": "upload",
            "status_code": post.status_code,
            "key": payload.get("key"),
        }



# -- helpers -------------------------------------------------------------------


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


def _tool_payload(result: Any) -> Any:
    """MCP tool results arrive as `{"content": [{"type": "text", "text": json}]}`."""
    if not isinstance(result, dict):
        return result
    if result.get("isError"):
        raise MekoError(f"MCP tool error: {str(result.get('content'))[:300]}")
    content = result.get("content")
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                text = part.get("text") or ""
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    return {"text": text}
    return result


def _as_list(payload: Any, key: str) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        for candidate in (key, "items", "datapacks", "results", "data"):
            value = payload.get(candidate)
            if isinstance(value, list):
                return value
    if isinstance(payload, list):
        return payload
    return []


def _safe_json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError:
        return {"raw": r.text[:500]}
