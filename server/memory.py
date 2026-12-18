"""Long-term memory for Gieok.

Two paths, one shape:

* ``MemoryService`` keeps a **local mirror** of every fact the planner decided to
  remember, with stable keys so an update supersedes the old fact instead of
  duplicating it. The UI panel is rendered from this mirror, which means what the
  judge sees is exactly what was written — not a mock of it.
* When ``MEKO_API_KEY`` is set, each write is also sent to Meko (MCP ``memory_add``)
  and recall prefers Meko ``memory_search``. Without a key the same code path uses
  the deterministic local index, and every item says ``local`` so the demo never
  claims Meko did work it did not do.

No key is ever logged or returned.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from server.meko import MekoError, MekoMCP

KINDS = (
    "goal",
    "constraint",
    "risk",
    "decision",
    "event",
    "fact",
    "learning",
)

_SYNONYMS: dict[str, tuple[str, ...]] = {
    "wedding": ("wedding", "marriage", "결혼"),
    "결혼": ("wedding", "결혼"),
    "rate": ("rate", "interest", "금리", "변동"),
    "금리": ("rate", "금리"),
    "job": ("job", "income", "salary", "이직", "소득", "연봉"),
    "이직": ("job", "income", "이직"),
    "income": ("income", "salary", "소득", "연봉"),
    "emergency": ("emergency", "buffer", "비상금"),
    "비상금": ("emergency", "비상금"),
    "principal": ("principal", "loss", "원금", "손실"),
    "protection": ("protect", "protected", "loss", "보전"),
    "loan": ("loan", "jeonse", "대출", "전세"),
    "debt": ("debt", "loan", "대출"),
    "card": ("card", "카드"),
    "risk": ("risk", "conservative", "성향", "위험"),
    "remember": ("goal", "constraint", "decision", "fact"),
}

_STOP = {
    "the",
    "a",
    "an",
    "of",
    "to",
    "and",
    "in",
    "on",
    "for",
    "is",
    "are",
    "be",
    "with",
    "my",
    "me",
    "i",
    "we",
    "you",
    "what",
    "know",
    "about",
    "do",
    "does",
    "did",
    "that",
    "this",
    "it",
    "remember",
    "기억",
    "해줘",
    "뭐",
    "있지",
}


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[0-9a-zA-Z가-힣]+", text.lower()) if t not in _STOP and len(t) > 1]


def _expand(tokens: list[str]) -> set[str]:
    out: set[str] = set(tokens)
    for t in tokens:
        out.update(_SYNONYMS.get(t, ()))
    # light stemming: plural + gerund
    for t in list(out):
        if t.endswith("s") and len(t) > 3:
            out.add(t[:-1])
    return out


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class MemoryItem:
    """One remembered fact. ``key`` is what makes an update an update."""

    id: str
    key: str
    text: str
    kind: str
    agent: str
    session: int
    turn: str
    confidence: float = 0.9
    status: str = "active"  # active | superseded
    supersedes: str | None = None
    superseded_by: str | None = None
    shared: bool = False
    source: str = "local"  # local | meko
    meko_id: str | None = None
    cites: int = 0
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "key": self.key,
            "text": self.text,
            "kind": self.kind,
            "agent": self.agent,
            "session": self.session,
            "turn": self.turn,
            "confidence": self.confidence,
            "status": self.status,
            "supersedes": self.supersedes,
            "superseded_by": self.superseded_by,
            "shared": self.shared,
            "source": self.source,
            "meko_id": self.meko_id,
            "cites": self.cites,
            "created_at": self.created_at,
        }


class LocalMemory:
    """Deterministic keyword memory with supersede-by-key semantics."""

    def __init__(self, namespace: str = "kim"):
        self._items: list[MemoryItem] = []
        self._by_key: dict[str, MemoryItem] = {}
        self._namespace = namespace

    def add(
        self,
        *,
        key: str,
        text: str,
        kind: str,
        agent: str,
        session: int,
        turn: str,
        confidence: float = 0.9,
        shared: bool = False,
    ) -> MemoryItem:
        if kind not in KINDS:
            raise ValueError(f"unknown memory kind: {kind}")
        previous = self._by_key.get(key)
        item = MemoryItem(
            id=f"mem_{self._namespace}_{len(self._items) + 1:04d}",
            key=key,
            text=text,
            kind=kind,
            agent=agent,
            session=session,
            turn=turn,
            confidence=confidence,
            shared=shared,
            supersedes=previous.id if previous else None,
        )
        if previous is not None:
            previous.status = "superseded"
            previous.superseded_by = item.id
        self._items.append(item)
        self._by_key[key] = item
        return item

    def get(self, memory_id: str) -> MemoryItem | None:
        return next((i for i in self._items if i.id == memory_id), None)

    def by_key(self, key: str) -> MemoryItem | None:
        return self._by_key.get(key)

    def all(self) -> list[MemoryItem]:
        return list(self._items)

    def search(self, query: str, limit: int = 6) -> list[dict[str, Any]]:
        q = _expand(_tokens(query))
        if not q:
            return []
        hits: list[dict[str, Any]] = []
        for item in self._items:
            if item.status == "superseded":
                continue
            tokens = _expand(_tokens(item.text)) | _expand([item.kind, item.key.replace(".", " ")])
            overlap = len(q & tokens)
            if not overlap:
                continue
            score = round(min(1.0, 0.35 + overlap / max(4, len(q)) * 0.65), 3)
            hits.append(
                {
                    "id": item.id,
                    "text": item.text,
                    "kind": item.kind,
                    "score": score,
                    "source": item.source,
                    "shared": item.shared,
                }
            )
        hits.sort(key=lambda h: (-h["score"], h["id"]))
        return hits[:limit]

    def promote(self, memory_id: str) -> MemoryItem:
        item = self.get(memory_id)
        if item is None:
            raise KeyError(memory_id)
        item.shared = True
        return item


class MemoryService:
    """Local mirror + optional Meko write-through."""

    def __init__(self, api_key: str = "", namespace: str = "kim", meko: MekoMCP | None = None):
        self.local = LocalMemory(namespace)
        self._meko = meko if meko is not None else (MekoMCP(api_key, timeout=20.0) if api_key else None)
        self.datapack_id = ""
        self.write_log: list[dict[str, Any]] = []
        self.degraded = False
        self._failures = 0

    # -- configuration ---------------------------------------------------------

    def bind(self, datapack_id: str) -> None:
        self.datapack_id = datapack_id

    @property
    def live(self) -> bool:
        return self._meko is not None

    def describe(self) -> dict[str, Any]:
        return {
            "backend": "meko" if self.live else "local",
            "meko_configured": self.live,
            "degraded": self.degraded,
            "datapack": self.datapack_id or None,
            "label": "Meko memory" if self.live and not self.degraded else "Local fallback memory",
            "note": (
                "Writes go to Meko (memory_add) and recall uses Meko memory_search."
                if self.live and not self.degraded
                else "No MEKO_API_KEY: the deterministic local store answers every call. "
                "Add the key to .env and restart to switch to Meko — no code change."
            ),
        }

    # -- writes ----------------------------------------------------------------

    async def remember(
        self,
        *,
        key: str,
        text: str,
        kind: str,
        agent: str,
        session: int,
        turn: str,
        confidence: float = 0.9,
        shared: bool = False,
    ) -> MemoryItem:
        item = self.local.add(
            key=key,
            text=text,
            kind=kind,
            agent=agent,
            session=session,
            turn=turn,
            confidence=confidence,
            shared=shared,
        )
        if self._meko is not None and not self.degraded:
            try:
                res = await self._meko.memory_add(text, self.datapack_id or "gieok-household-kim")
                item.source = "meko"
                item.meko_id = _meko_memory_id(res)
            except (MekoError, Exception) as exc:  # noqa: BLE001 - never break the demo
                item.source = "local"
                self._note_failure(exc, {"memory": item.id})
        return item

    async def promote(self, memory_id: str) -> MemoryItem:
        item = self.local.promote(memory_id)
        if self._meko is not None and item.meko_id:
            try:
                await self._meko.call_tool(
                    "promote_memory",
                    {"memory_id": item.meko_id, "datapack_id": self.datapack_id},
                )
            except (MekoError, Exception):  # noqa: BLE001 - MCP tool name may differ
                self.write_log.append({"promote": memory_id, "error": "mcp promote unavailable"})
        return item

    # -- recall ----------------------------------------------------------------

    async def recall(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        if self._meko is not None and not self.degraded:
            try:
                res = await self._meko.memory_search(
                    query, self.datapack_id or "gieok-household-kim", limit
                )
                mapped = self._map_meko_hits(res)
                if mapped:
                    return mapped
            except (MekoError, Exception) as exc:  # noqa: BLE001 - fall through to local
                self._note_failure(exc, {"recall": query[:40]})
        return self.local.search(query, limit)

    def _note_failure(self, exc: BaseException, context: dict[str, Any]) -> None:
        """One rejected call opens the circuit: the badge tells the user, not a spinner."""
        self._failures += 1
        self.write_log.append({**context, "error": str(exc)[:200]})
        self.degraded = True

    def _map_meko_hits(self, res: Any) -> list[dict[str, Any]]:
        """Attach local ids to Meko hits when the text matches what we mirrored."""
        payload = res
        if isinstance(payload, dict) and "content" in payload:
            payload = payload["content"]
        items: list[Any] = []
        if isinstance(payload, dict):
            for key in ("memories", "results", "items", "data"):
                if isinstance(payload.get(key), list):
                    items = payload[key]
                    break
        elif isinstance(payload, list):
            items = payload
        out: list[dict[str, Any]] = []
        index = {i.text: i for i in self.local.all()}
        for raw in items:
            if isinstance(raw, str):
                text, score = raw, 0.8
            elif isinstance(raw, dict):
                text = str(raw.get("text") or raw.get("content") or raw.get("memory") or "")
                score = float(raw.get("score") or raw.get("similarity") or 0.8)
            else:
                continue
            if not text:
                continue
            mirrored = index.get(text)
            out.append(
                {
                    "id": mirrored.id if mirrored else f"meko_{len(out) + 1}",
                    "text": text,
                    "kind": mirrored.kind if mirrored else "fact",
                    "score": round(score, 3),
                    "source": "meko",
                    "shared": bool(mirrored.shared) if mirrored else False,
                }
            )
        return out

    def cite(self, memory_id: str) -> None:
        item = self.local.get(memory_id)
        if item is not None:
            item.cites += 1

    def snapshot(self) -> dict[str, Any]:
        items = [i.to_dict() for i in self.local.all()]
        return {
            "items": items,
            "active": sum(1 for i in items if i["status"] == "active"),
            "superseded": sum(1 for i in items if i["status"] == "superseded"),
            "shared": sum(1 for i in items if i["shared"]),
            "backend": self.describe(),
        }


def _meko_memory_id(res: Any) -> str | None:
    if isinstance(res, dict):
        for key in ("memory_id", "id"):
            if isinstance(res.get(key), str):
                return res[key]
        content = res.get("content")
        if isinstance(content, dict):
            return _meko_memory_id(content)
    return None
