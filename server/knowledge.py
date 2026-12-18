"""Local knowledge index.

The judge-facing demo must work with no API key, so the same synthetic rule cards
that `scripts/seed_datapack.py` uploads to Meko are also indexed here with plain
keyword scoring. Meko remains the source of truth when a key is present; this file
is the offline fallback and it says so in every citation.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DOC_DIR = ROOT / "data" / "knowledge"

_SYNONYMS = {
    "isa": ("isa", "tax", "wrapper", "account"),
    "tax": ("tax", "isa", "pension", "irp", "credit"),
    "wedding": ("wedding", "goal", "principal", "protected", "deposit"),
    "principal": ("principal", "protected", "loss", "guarantee"),
    "loss": ("loss", "principal", "protected", "risk"),
    "emergency": ("emergency", "accessible", "cma", "mmf", "buffer"),
    "rate": ("rate", "floating", "variable", "step", "loan"),
    "loan": ("loan", "jeonse", "rate", "repayment"),
    "deposit": ("deposit", "rate", "protected", "maturity"),
    "buffer": ("buffer", "liquid", "emergency", "cma"),
    "repay": ("repay", "debt", "interest", "payoff"),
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
    "i",
    "we",
    "what",
    "how",
    "does",
    "do",
}


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOP and len(t) > 1]


def _expand(tokens: list[str]) -> set[str]:
    out: set[str] = set(tokens)
    for t in tokens:
        out.update(_SYNONYMS.get(t, ()))
    return out


def _title(path: Path, text: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return path.stem.replace("-", " ").title()


class KnowledgeBase:
    """Four short rule cards, scored with keyword overlap. Deterministic."""

    def __init__(self, doc_dir: Path = DOC_DIR):
        self._docs: list[dict[str, Any]] = []
        if doc_dir.exists():
            for path in sorted(doc_dir.glob("*.md")):
                text = path.read_text(encoding="utf-8")
                self._docs.append(
                    {
                        "id": f"kb_{path.stem.replace('-', '_')}",
                        "title": _title(path, text),
                        "text": text,
                        "file": path.name,
                        "tokens": set(_tokens(text)),
                    }
                )

    def search(self, query: str, limit: int = 2) -> list[dict[str, Any]]:
        q = _expand(_tokens(query))
        if not q:
            return []
        hits: list[dict[str, Any]] = []
        for doc in self._docs:
            overlap = len(q & doc["tokens"])
            if not overlap:
                continue
            score = round(min(1.0, overlap / max(3, len(q))), 3)
            hits.append(
                {
                    "id": doc["id"],
                    "title": doc["title"],
                    "excerpt": _excerpt(doc["text"], q),
                    "score": score,
                    "source": "local-knowledge",
                }
            )
        hits.sort(key=lambda h: (-h["score"], h["id"]))
        return hits[:limit]

    def get(self, doc_id: str) -> dict[str, Any] | None:
        for doc in self._docs:
            if doc["id"] == doc_id:
                return {"id": doc["id"], "title": doc["title"], "text": doc["text"]}
        return None

    @property
    def count(self) -> int:
        return len(self._docs)


def _excerpt(text: str, query: set[str], width: int = 180) -> str:
    """Longest-scoring line, trimmed — keeps citations short enough for a card."""
    best, best_hits = "", 0
    for raw in text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("#") or stripped.startswith("|") or stripped.startswith("```"):
            continue
        line = stripped.strip(" -*|>")
        line = line.replace("**", "").replace("*", "").replace("`", "").strip()
        if len(line) < 24:
            continue
        hits = len(query & set(_tokens(line)))
        if hits > best_hits:
            best, best_hits = line, hits
    if not best:
        best = " ".join(text.split())[:width]
    return best if len(best) <= width else best[: width - 1].rstrip() + "…"
